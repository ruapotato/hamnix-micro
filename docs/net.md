<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Networking: TCP/IP, SSH and 9P over the USB link

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

The device's USB port can be an Ethernet interface (the `net` or `ecm`
function, [`usb.md`](usb.md)); this document is what runs on it:

* **netd**, the TCP/IP stack, as a file server in user space, the way
  Plan 9's `/net` is (no kernel code: the kernel only has the Ethernet
  frames, `/net/ether0`);
* **ping**, **nc**, and a library for programs to dial and listen;
* **names**: `/etc/ndb`, the connection server `/net/cs` and the DNS
  resolver `/net/dns`, served by netd (section 2a);
* **ssh**, an SSH-2 server and client in one program;
* **exportfs -n**, 9P over TCP (Linux: `mount -t 9p -o trans=tcp`);
* **network mounts** (`mount 192.168.7.1 /n/pc`, `srv ADDRESS NAME`) and
  **cpu**, 9P across machines (2026-12-04, [`9p.md`](9p.md), "Network mounts
  and cpu"), on **raw streams** (section 1).

Since 2026-12-04 the QEMU boards have a network too: the MPS2's LAN9118
Ethernet controller as `/net/ether0` (`drivers/net/lan9118.ad`), on QEMU's
user-mode network (`-nic user,net=192.168.7.0/24,host=192.168.7.1`): the
device is 192.168.7.2 as on the USB link and 192.168.7.1 is the PC's own
127.0.0.1, with no root and nothing changed on the PC. netd, ping and nc
are in their images, and ssh in the Cortex-M7 board's since 2026-12-12
(that image is Hamnix Micro on a PC, [`hosted.md`](hosted.md), which
forwards its ssh port); `make test` and `make test-m4` run network mounts
and cpu over it (`tests/9p/net9p_test.py`).

It was emulator-tested (Renode, the Feather image, frames through the USB
controller model: `tests/nrf52/net_test.py`) and **run on the real Feather
on 2026-12-03** against this PC's own OpenSSH, ping, nc and NetworkManager
(section 9). The Teensy 4.1 has its USB controller driver since
2026-12-04 ([`usb.md`](usb.md), section 8a): `tests/nrf52/net_test.py`
runs unchanged against its image in QEMU and a register model of its
controller (`make test-teensy`, step `usbsys`); never on a board.

## Quick start

```sh
hamsh$ usb set serial net                         # the device: console and Ethernet
```

On a Linux PC the interface appears as `enx02...`. The device's DHCP
server gives the PC 192.168.7.1/24 with no router and no DNS server, so
nothing but the route to this link changes. If NetworkManager leaves the
interface alone (it did here), a connection that is not saved does it:

```sh
pc$ nmcli connection add save no type ethernet ifname enx02df068b3e18 con-name hm \
        ipv4.method auto ipv4.never-default yes ipv6.method link-local
pc$ nmcli connection up hm                        # ... and later: nmcli connection delete hm
pc$ ping 192.168.7.2
```

To log in, put your public key on the device (an ed25519 key: `ssh-keygen
-t ed25519`), then use the PC's ssh:

```sh
hamsh$ mkdir /etc/ssh                             # on the flash when /n/flash/etc exists
hamsh$ echo 'ssh-ed25519 AAAA... you@pc' > /etc/ssh/authorized_keys
pc$ ssh hamnix@192.168.7.2                        # any user name; the key decides
pc$ ssh hamnix@192.168.7.2 'ls /bin | wc'
```

The host key is made at the first login (or with `ssh -K`, which prints
its fingerprint). A shell on the device sees netd's files after `mount -a
/srv/net /net`; programs (ssh, nc, ping) mount it themselves.

## 1. How it is built

```
  PC  <--USB (NCM)-->  /net/ether0  <-- netd's reader thread (blocks reading frames)
                                          | rf + a semaphore
                                         netd  -- TCP/IP, ARP, DHCP, the 9P tree
                          9P (/srv/net) /    \  a socketpair per conversation (frames, credit)
                    mount -a /srv/net /net    ssh -D, nc, ping, exportfs -n ...
```

* **netd** owns `/net/ether0/data`. A read of it waits for a frame, and
  netd's main loop must never wait, so a second thread of netd
  (`rx_thread`, on a 512-byte stack inside netd's block; handbook, section
  6.7) does that read into netd's frame buffer and says so with a
  semaphore; it waits on another semaphore until the main loop has taken
  the frame. Until 2026-12-03 a helper process, netrx, did that and passed
  each frame on a pipe. netd polls every pipe it has with `read_nb` and the
  frame semaphore without waiting; when a round found nothing it yields,
  which the kernel turns into a wait for the next pipe write or semaphore
  release anywhere, at most 250 ms: that is the clock of TCP's
  retransmissions. netd writes frames to `/net/ether0/data` itself.
* **The file tree.** netd posts a socketpair end as `/srv/net` and serves
  9P2000 on it. `mount -a /srv/net /net` puts it after `#c/net`, so `/net`
  holds `ether0` and netd's files. Every mount of `/srv/net` (each program
  that dials does one in its own namespace) shares one kernel connection.

| file | |
|--|--|
| `/net/ipifc` | read: `addr 192.168.7.2/24`, `host 192.168.7.1` (what DHCP gives the PC), `mac`, `peer` (the PC's MAC), `dhcp on N` (offers made), `dns 192.168.7.1 queries N` (the DNS server and the queries sent), `mtu 1500`, frame counters, the listeners. Write: a line of `/etc/net.conf` (section 3) |
| `/net/tcp/clone` | opening it makes a conversation N; the open file is then N's `ctl` (Plan 9's clone) |
| `/net/tcp/N/ctl` | read: `N`. Write: `connect A.B.C.D!PORT [SRV]` (the write is answered when the call is up, or fails with the reason: `connection refused`, `connection timed out`), `announce PORT [SRV]` (the next call to PORT), `stream SRV`, `hangup` |
| `/net/tcp/N/data` | the bytes, read and written through 9P |
| `/net/tcp/N/local`, `remote` | `192.168.7.2!22` |
| `/net/tcp/N/status` | `Established rx 1234 tx 5678 rto 200 srtt 11 retrans 0 stream` |
| `/net/udp/...` | the same for UDP: a read or write of `data` is one datagram; `announce PORT` takes the first sender as the peer |
| `/net/icmp/...` | ICMP echo: `connect A.B.C.D`; a write sends an echo request with the data, a read is a reply (its sequence number, then the data) |
| `/net/cs` | the connection server: write `tcp!pc!ssh`, read `/net/tcp/clone 192.168.7.1!22` (section 2a) |
| `/net/dns` | the DNS resolver: write `example.org` (or `example.org ip`), read `example.org ip 93.184.215.14` (section 2a) |

A conversation lives while a file of it is open or a stream is attached;
TCP's ends when the last goes (FIN; a reset for one not yet up).

**Why programs do not move their bytes through 9P.** Until 2026-12-03 the
kernel's 9P client had one request at a time per connection, so a read of a
data file that waited for the network held up every user of `/net`. It now
keeps many in flight and netd keeps up to four such reads waiting
(`9p.md`, "Many requests at once"), so `data` works beside everything else
(a read waits at most 30 s) and is fine at the shell; but every piece is a
request and a reply through the kernel, and programs instead
attach a **stream**: they make a socketpair, post one end in `/srv` and
name it after the address (`connect 192.168.7.1!22 nd12.1`); netd takes the
end and removes the name. The bytes then travel on that pipe pair as
frames: a type byte, a 2-byte length, the payload. netd to program: `d`
data, `h` the peer is done (FIN), `x` an error (its text); program to netd:
`d` data, `k` credit (2 bytes), `h` done sending. A pipe holds 4 KiB, and
netd never waits on one: it writes no more than the credit the reader has
given back (the pipe's 4096 bytes to start with; `lib/net/dial.ad` returns
credit for every 2048 bytes it reads; a quarter of that until 2026-12-24,
from when a pipe held 1 KiB: one frame, then a wait). Reading what a program writes is
limited the other way, by room in the TCP send buffer, which is how a
program that writes too fast is held: its write waits. What it wrote is
taken when the buffer has room for a quarter of its size, or for the whole
of a shorter frame, never for less (since 2026-12-24: until then every ACK
made room for a few dozen bytes, which were taken and sent as a segment of
their own, and a file left the device in segments of 15 to 50 bytes).

**Raw streams** (2026-12-04): `connect A!P NAME raw` (and `announce`,
`stream`), or a listener line `listen tcp PORT raw CMD`: the pipe pair
carries the call's bytes alone, as Plan 9's data file does. netd still
never waits on it: it writes what fits with `write_nb` (system call 529:
0 when the pipe is full; a read that empties a full pipe wakes netd) and
reads what the program wrote with `read_nb`, as far as the send buffer has
room. The end of the pipe is the end of the call: the program closing it is
a FIN, and the peer's FIN (or a reset) closes the pipe once what came
before it has been read; a pipe cannot be half closed, so a raw call has no
"done sending, still reading". TCP only. Such a descriptor is what the
kernel's 9P client can be given as a mount's transport (`mount ADDRESS` through `srv`, `cpu`)
and what a plain program can read and write: `lib/net/dial.ad`'s
`net_dial_raw("tcp!A!P")` returns it, and `listen tcp 7007 raw /bin/cat`
is an echo server. `/net/tcp/N/status` says `stream raw`, and `stream raw
sealed` once the program that holds the stream has written `seal hold IN
OUT` and `seal keys OUT IN` to the conversation's ctl file: from then on
netd seals what the program writes and opens what arrives
([`9p.md`](9p.md), "Encryption between machines"; `lib/p9s.ad`).
`/net/ipifc` counts the records it refused.

**Listeners** are Plan 9's `listen`: for a call to a listened port netd
starts the command with the call's stream as descriptors 0 and 1 and
`NETDIR=/net/tcp/N` in its environment (`ssh -D` for port 22 unless
`/etc/net.conf` says otherwise). The command speaks the frames through
`lib/net/dial.ad` (`net_listen_fd`); with `raw` in the listen line the
command reads and writes the call's bytes as they are (above).

## 2. Programs: lib/net/dial.ad

```
from lib.net.dial import NetConn, net_dial, net_announce, net_listen_fd, net_read, net_write, net_hangup, net_close, net_err
c: NetConn
if net_dial(&c, "tcp!192.168.7.1!22") < 0:      # also udp!A!P, icmp!A; net_announce(&c, "tcp!2222")
    say(&net_err[0])
n: int64 = net_read(&c, &buf[0], 1024, nb)       # > 0 bytes, 0 the peer is done, -1 error,
                                                 # -2 nothing yet (nb = 1: never waits)
net_write(&c, &buf[0], n)
```

There is no socket system call and no poll: a program that waits on the
network and on something else (ssh: the network and its shell) polls both
with `nb` set and yields when neither had anything.

## 2a. Names: /etc/ndb, /net/cs, /net/dns

Plan 9's connection server (`ndb/cs`) and DNS resolver (`ndb/dns`), served
by netd itself as `/net/cs` and `/net/dns` (no process of their own: on the
Feather a process costs a 3.5 KB kernel stack). Programs that dial give
names and `lib/net/dial.ad` asks `/net/cs`; `nc`, `ping` and `ssh` take
names that way:

```sh
hamsh$ cat /etc/ndb
sys=pc
  dom=pc.test ip=192.168.7.1
tcp=hm-echo port=7300
dns=192.168.7.1
hamsh$ csquery 'tcp!pc!ssh' 'icmp!pc' 'tcp!*!9fs'
/net/tcp/clone 192.168.7.1!22
/net/icmp/clone 192.168.7.1
/net/tcp/clone *!564
hamsh$ dnsquery files.test
files.test ip 10.9.8.7
files.test ip 10.9.8.6
hamsh$ ssh hamnix@pc 'uname -a'        # nc pc 7300, ping pc: the same
```

(Quote the addresses at the shell: `*` and `$` mean something to it.)

* **`/etc/ndb`**, Plan 9's ndb(6) format (Plan 9 keeps it in
  `/lib/ndb/local`; here `/etc`, with `/etc/net.conf`, on the flash when
  `/n/flash/etc` exists). An entry is a line that starts in the first column
  and the lines indented below it; tuples `attr=value`; `#` starts a
  comment. What is looked at: `sys=` and `dom=` with `ip=` (a host), `tcp=`
  or `udp=` with `port=` (a service), `dns=` (the DNS server; the first one
  in the file), and any attribute for `$attr`. The file is read at each
  question (lines up to 127 bytes), so an edit counts at once.
* **`/net/cs`**: write `net!host!service` (`net` is `tcp`, `udp`, `icmp`,
  or `net` for tcp; `icmp!host` has no service), then each read gives one
  line, `/net/tcp/clone A.B.C.D!PORT`, until there are no more (up to four,
  one per address DNS gave). A host is a dotted address, `*` (an announce:
  `/net/tcp/clone *!22`), `$attr` (the attribute's value in ndb:
  `net!$dns!domain`), a name `/etc/ndb` knows, or else a name for DNS. A
  service is a number, a name in ndb, or one of the well-known names
  (`echo discard ftp ssh telnet smtp domain http ntp https 9fs`, Plan 9's
  `/lib/ndb/common`). A translation that fails fails the write, with the
  reason as the error: `cs: unknown protocol`, `cs: can't translate
  service`, `dns: name does not exist`, `dns: no answer from the server`.
* **`/net/dns`**: write `name` or `name ip` (also `name a`); each read
  gives `name ip A.B.C.D`. A records only: the stack has no IPv6 beyond the
  link-local echo, so AAAA would be no use.
* **The resolver.** A query (recursion desired) goes over UDP from one port
  of netd's to port 53 of the `dns=` server of `/etc/ndb`, or, without one,
  of the PC at the other end of the link (`host` of `/etc/net.conf`: run a
  forwarder there, for example dnsmasq on 192.168.7.1). No answer in 1 s:
  asked again, then after 2 s more a third time, then the write fails
  (about 5 s). The answer's A records are taken, wherever a CNAME chain put
  them. Answers are remembered for their TTL (at most an hour), "no such
  name" and "no address" for a minute, in `NET_DNSC` places (4 on the
  Feather, 16 elsewhere; the one that ends first makes room). Names are
  not case-sensitive (they are lowered); labels of letters, digits, `-` and
  `_`, a name up to 63 bytes.
* **How a write waits.** A write that needs DNS is answered when the
  answer comes, as a `connect` is; netd's loop goes on meanwhile. Each open
  file that has asked something holds one of `NET_NQ` places (2 on the
  Feather, 4 elsewhere) until it is closed; `Tflush` drops a waiting
  question.
* **dial.** `net_dial(&c, "tcp!pc!ssh")`: an address whose host or service
  is not numeric is written to `/net/cs` first, and the clone file and the
  address of the answer are used; a numeric one goes to netd directly, as
  before. `net_announce(&c, "tcp!*!ssh")` and `net_dial_raw` too (`mount pc:564 /n/pc`). `ssh` keeps a server's key
  in `known_hosts` under the name as typed, as OpenSSH does.

**Costs.** netd: code +5.6 KB on the Feather (22,827 -> 28,385 bytes of
text, -Oz), +7.4 KB on the Teensy (its programs run from RAM there); its
data +160 bytes on the Feather, whose block stays 28 KB: the 512-byte
buffer `/etc/net.conf` was read into is gone (the file is read by lines,
as `/etc/ndb` is) and the never-read `fid_open` table with it; +1.3 KB on the
Teensy. `nc` +432 bytes, `ping` +480, `ssh` +576 (the call through cs, longer
names); `csquery` 1.8 KB, `dnsquery` 1.9 KB. The kernel: nothing. On the
Feather `usb` and `netd` moved into the base `/bin` (it has 130 KB to spare):
the overflow part had no room below 0xE0000 for netd's growth.

**Not done**: PTR (address to name), AAAA, DNS over TCP (an answer that
does not fit 1400 bytes is cut), the DHCP server handing the PC a DNS
server, the device's own name (`sysname`), ndb's other files and its
`database=` line, `cs`'s `!attr=value` queries.

## 2b. Moving files and talking to the web: hget, scp and sftp, httpd

Since 2026-12-12. Emulator-tested only (`tests/net/web_test.py`; https:
`tests/net/tls_test.py`, section 2c).

### hget

```
hamsh$ hget http://192.168.7.1:8000/notes.txt
hamsh$ hget http://pc/music/song.mp3 -o /sd/music/song.mp3
hamsh$ hget -v http://example.org/          # the answer's status line and headers on standard error
hamsh$ hget https://example.org/ -o /tmp/index.html       # TLS 1.3, section 2c
```

Plan 9's `hget`: one HTTP/1.1 `GET` through `/net` (`user/progs/hget.ad`).
The host's name goes through `/net/cs` (`/etc/ndb`, then DNS); the body
goes to standard output or to `-o FILE`. It takes a body with a
`Content-Length`, a chunked body (chunk extensions and trailers passed
over) and a body that ends when the server closes; it follows redirects
(301, 302, 303, 307, 308: a full URL, `//host/path`, a path, or a name
beside the page; five at most). Any answer that is not 2xx prints its status line on
standard error, writes no body and ends with status 1; so does a body
that ends before its announced length (what came is written).

**https** goes through TLS 1.3 since 2026-12-13 (section 2c): `hget
https://HOST/PATH` checks the server's certificate against the roots in
`/etc/ssl/cert.pem`, the host name and the clock, and refuses in words
when any of it fails; there is no switch to skip the check. A redirect
may lead from http to https and back. `-v` also says the cipher, how long
the handshake took and, at the end, how many bytes came in how long.
Not done either: cookies, authentication, compression, proxies, `POST`.

### scp and sftp: the device's ssh server takes files

```
pc$ scp notes.txt hamnix@192.168.7.2:/tmp/
pc$ scp -r hamnix@192.168.7.2:/sd/music .
pc$ sftp hamnix@192.168.7.2
```

A PC's stock OpenSSH copies files both ways. **What was built is the SFTP
subsystem, not the old scp protocol**, because that is what current
OpenSSH uses for both commands: since OpenSSH 9.0 `scp` speaks SFTP by
default (the old protocol needs `scp -O`, and runs a program called `scp`
on the server through the shell, with the quoting problems that made
OpenSSH leave it). One server, `sftpd` (`user/progs/sftpd.ad`: SFTP
version 3 on its standard input and output), gives both `scp` and `sftp`,
and `sshfs` as far as its requests are covered. `scp -O` is not
supported and says so (`hamsh: command not found: scp`).

ssh's server starts `/bin/sftpd` for the subsystem request `sftp`, **as the
user the caller's key logs in as** ([`users.md`](users.md)): a key whose
line says `user=none` copies into and out of `/tmp` and reads what
everybody may read; everything else is "Permission denied". Names that do
not start with `/` are below the user's home (`/home`; `/tmp` for `none`).

Requests: open, close, read, write, stat, lstat, fstat, setstat and
fsetstat (the permission bits, through `chmod`, where the file has a mode
of its own; times and owners are not set, so `scp -p` keeps modes and
not times), opendir, readdir, remove, mkdir, rmdir, realpath, rename
(files in memory and on the flash; the card has no rename), and
`limits@openssh.com`, by which the client learns to ask for at most 4096
bytes per read or write. A client that asks for more is answered with
less (a short read) or has its data taken in pieces: no buffer is larger
than 4.6 KB whatever the client sends. No links (`readlink`, `symlink`
are "unsupported"), no other extension (`posix-rename`, `statvfs`,
`fsync`, `hardlink`). Eight files or directories open at once in a
session. Files past 4 GB: no.

Speed is the ssh server's (chacha20-poly1305 and the TCP window in a
program): 70 KB go either way in under a second in the emulator; not
measured on a board.

### httpd: a directory of the namespace, read-only

```
hamsh$ echo 'listen tcp 80 raw /bin/httpd /tmp/www' > /net/ipifc      # on, until the next start
hamsh$ echo 'unlisten 80' > /net/ipifc                               # off
hamsh$ echo 'listen tcp 80 raw /bin/httpd -o /sd/www' > /net/ipifc   # the card: as the owner (below)
```

or the `listen` line in `/etc/net.conf` to have it at every start. **It is
off unless a line says so**; like ssh it is a listener's command: netd
starts one `httpd` for each call (`user/progs/httpd.ad`), one request per
call (`Connection: close`).

* `GET` and `HEAD` only; anything else is `405` with `Allow: GET, HEAD`.
  Nothing is ever written, created or run.
* A file is sent with its length, a type by its suffix (html, txt, css,
  js, json, png, jpg, gif, svg, wav, mp3, pdf; else
  `application/octet-stream`) and `Last-Modified` when it has a time; a
  device file, a file of `/proc` (and an empty file) is sent until it
  ends, without a length.
* A directory: its `index.html` if it has one, else a listing of its
  names (escaped in the text and in the links); asked for without its
  last slash it is redirected to the name with it.
* **Nothing above the directory.** The request's path (also of the
  absolute form `GET http://host/path`) is decoded (`%XX`) first, then taken apart at the slashes: empty parts and `.` are
  dropped, `..` goes back one part and never above the root; the file's
  name is the directory and those parts. There are no links to follow.
  (What the namespace binds below the directory is served: it is the
  directory.)
* Names that start with a dot are neither served nor listed (`404`).
* A request must be whole within 10 s and 2 KB: `408`, `431`.
* **Whom it runs as: `none`.** It becomes the user `none` before it
  reads the request, as Plan 9's httpd does, and so serves only what
  everybody may read below the directory (`403` otherwise); a mistake in
  it cannot hand out the host key. That leaves out the whole card (the
  owner's alone, [`users.md`](users.md)) and flash files written before
  modes existed (`chmod 644` them). `httpd -o DIR` stays the host owner,
  as other listeners do, and serves what the owner can read below DIR:
  `listen tcp 80 raw /bin/httpd -o /sd/www` for a site on the card.
* **Not there**: TLS (what it serves is readable on the network path;
  lib/tls is a client only), authentication, ranges, compression, a log, virtual hosts, keep-alive.
  netd has four listeners in all.

## 2c. TLS 1.3: lib/tls, hget https://

Since 2026-12-13. **Emulator-tested only** (`tests/net/tls_test.py`, the
known-answer tests below); the same code was run on this PC against
example.com, www.google.com, letsencrypt.org, github.com and
www.cloudflare.com with Debian's root bundle (the PC build of the tests,
through a local relay), never on a board.

A TLS 1.3 client (RFC 8446) in `lib/tls/tls.ad`, the certificate checks in
`lib/tls/x509.ad`; `hget` is its first user, and any program can call it
over a NetConn of `lib/net/dial.ad` or any other byte stream (two
functions, read and write, are handed to `tls_init`):

```
from lib.tls.tls import Tls, tls_init, tls_handshake, tls_read, tls_write, tls_close, tls_clock, tls_roots, tls_net_rd, tls_net_wr, tls_err
t: Tls                                         # about 32 KB: a global
net_dial(&c, "tcp!example.org!https")
tls_init(&t, cast[uint64](&c), tls_net_rd, tls_net_wr)
if tls_handshake(&t, "example.org", tls_clock(), tls_roots()) < 0:
    ... tls_err says why ...
tls_write(&t, buf, n) ; tls_read(&t, buf, n) ; tls_close(&t)
```

**What it speaks.** TLS 1.3 only (a server with nothing newer than 1.2
gets "the server does not speak TLS 1.3"). Key exchange X25519 only; a
server without it answers handshake_failure, and one that asks for another
group with a HelloRetryRequest is refused in words. Ciphers
TLS_CHACHA20_POLY1305_SHA256, offered first because it is the faster one on
a processor without AES instructions, and TLS_AES_128_GCM_SHA256, which
every TLS 1.3 server must have. The server's signature: ECDSA P-256 or
P-384, RSA-PSS (RSA keys of 1024 to 4096 bits) or Ed25519. The name is
sent (SNI) unless it is an address. No session resumption, no 0-RTT, no
ALPN (HTTP/1.1 is what the server assumes), no client certificate (a server
that asks for one gets an empty Certificate, which most accept).
NewSessionTicket is passed over; KeyUpdate is followed. Handshake bytes
left over where the keys change (behind the ServerHello in its record,
behind the Finished, behind a KeyUpdate) end the call with the alert
`unexpected_message`, as RFC 8446 5.1 asks (since 2026-12-24; the only
alert this client sends beside `close_notify`). The end of a call
without TLS's close_notify is reported (`t.unclean`): hget then fails a
body that runs to the end of the call, since it may have been cut.

**The certificate check is not optional.** The server's chain must lead,
each certificate signed by the next (names equal byte for byte), to a root
in the roots file; the server may send the root too. Every certificate in
the chain, the root included, must be valid at the clock's time; each
signer must be a CA (basicConstraints) allowed to sign certificates
(keyUsage, when present) and within its path length; the server's
certificate must name the host in its subjectAltName (a DNS name, one
leftmost `*` label at most, which matches one label; or the address, for
`https://192.168.7.1/`; the common name is not looked at, as browsers no
longer do) and, if it has an extKeyUsage, allow serverAuth. An unknown
critical extension fails a certificate; name constraints are among them
(they are not checked here, so a CA limited by them is not trusted).
Signatures on certificates: RSA PKCS#1 v1.5 with SHA-256/384/512, ECDSA
P-256 and P-384 with SHA-256/384/512, Ed25519; SHA-1 and MD5 are refused.
What is said when it fails, as hget prints it:

```
hget: https://...: TLS: the certificate is not for 192.168.7.1: it names other.example, *.other.example
hget: https://...: TLS: expired.test's certificate expired on 2026-12-12
hget: https://...: TLS: unknown certificate authority: Unknown Root is not in /etc/ssl/cert.pem
hget: https://...: TLS: bad signature: ec.test's certificate is not signed by Test Intermediate
hget: https://...: the clock is not set, and https needs it to check the server's certificate (set it: date -s, or sntp SERVER)
hget: https://...: TLS: no trust roots: /etc/ssl/cert.pem cannot be read (docs/net.md, TLS: how to put a root bundle there)
```

Not done: revocation (CRL, OCSP, stapling), RSA-PSS signatures on
certificates (rare on the web), name constraints, P-521, AES-256-GCM.

**The roots: `/etc/ssl/cert.pem`.** Read when a call is checked, never
compiled in: PEM certificates, any number, any text between them (the
name is OpenSSL's default file, as on the BSDs, Alpine and macOS). None
is in this tree. The usual set is Mozilla's, as the curl project extracts
it from Firefox's source: <https://curl.se/docs/caextract.html>,
`cacert.pem`, licensed under the Mozilla Public License 2.0 (as the file's
own header says). About 145 roots, 225 KB. To put it on the device over
the USB network, from the PC:

```
pc$ curl -O https://curl.se/ca/cacert.pem
hamsh$ mkdir /sd/ssl                                       # the card has room
pc$ scp cacert.pem hamnix@192.168.7.2:/sd/ssl/cert.pem
hamsh$ mkdir /etc/ssl ; bind /sd/ssl /etc/ssl              # (a line for /n/flash/etc/hamsh.rc)
```

or onto the flash /etc (the Teensy's is 252 KB in all, so the whole bundle
hardly fits): only the roots one uses, cut out of the file with any
editor, `scp`'d to `/etc/ssl/cert.pem` (a file whose directory is on the
flash stays across a restart: `mkdir /n/flash/etc/ssl` first,
[`flash.md`](flash.md), "The convention"). Most of the web is under few roots: ISRG Root X1 and X2 (Let's
Encrypt), the GTS roots (Google), DigiCert Global Root G2, USERTrust RSA and
ECC, Amazon Root CA 1. The file is read in one pass per call (each root
decoded and compared with the chain's issuers); with the whole bundle on
the card that is about 225 KB read per handshake.

**Records and memory.** A server may send records of 16 KB; the client
asks for 4 KB ones (max_fragment_length 2^12, RFC 6066, and
record_size_limit 4097, RFC 8449), which OpenSSL's servers take (`hget -v`
says "records of at most 4 KB" when the server did) and most big sites do
not, so the receive buffer stays at the full 16 KB + 261 and the buffer for
the server's handshake messages at 12 KB (a certificate chain longer than
that is refused in words). What is sent goes in records of at most 2 KB.
A `Tls` is 32.9 KB, mostly those two buffers; with the certificate code's
4 KB for one root at a time and the big-number contexts (3.1 KB), hget's
data went from 5.6 KB to 50.3 KB and its code from 10.7 KB to 57.9 KB
(the Teensy build, `-Os`; on the QEMU board, `-O2`, 16.8 KB to 88.3 KB).
Its stack: at most 6.1 KB measured (an Ed25519 server: TweetNaCl's
verification), within the 8 KB every program has. The crypto: AES is
BearSSL's constant-time bitsliced code (no table indexed by a secret),
GHASH constant-time; ChaCha20-Poly1305 and X25519 as ssh has them; RSA and
ECDSA verify public values only and are not constant-time. The client's
random values come from lib/crypto/rand.ad (section 7), seeded as ssh's
are, its seed file `/etc/ssl/seed`.

**Speed.** In the emulator with one instruction per nanosecond (QEMU
`-icount shift=0`, the Cortex-M7 board's build): a whole handshake costs
about 50 million instructions with an RSA-2048 server certificate, 55
million with P-256 under an RSA intermediate, 77 million with P-384 under
an RSA-4096 root, 81 million with Ed25519 (X25519 twice and Ed25519's
verification are TweetNaCl's, the slow part). At the Teensy's 600 MHz and
about one instruction per cycle that is roughly 0.1 to 0.15 s per
handshake, estimated, not measured. The data: about 270 instructions per
byte over AES-128-GCM, 80 over ChaCha20-Poly1305 (200 KB: 68 and 30
million, plain http 14 million), so about 2 MB/s and 7 MB/s of the
processor at 600 MHz, more than the full-speed USB link carries.

**Tests.** `tests/net/tls_test.py` (`make test` and `make test-m4`,
section 11k): OpenSSL's `s_server` on this PC with certificates the test
makes each run (`tests/net/tlspki.py`: two roots of its own, an RSA
intermediate, P-256, RSA, P-384 and Ed25519 server keys, and each way a
certificate can be wrong); hget fetches through each, by address, by a
name of `/etc/ndb` and by a wildcard, through a server with only AES-GCM
and one with only ChaCha20, 200 KB compared with the same file over http,
a server that asks for a client certificate, a redirect from http to
https; and is refused, in words, by a certificate for another name, an
expired one, one not yet valid, one from an unknown CA, one with a bad
signature, one signed by a certificate that is not a CA, a TLS 1.2-only
server, a server without X25519, and without the clock or the roots
file. Known answers (`lib/tls/tlskat.ad`, generated by
`tests/crypto/gentlskat.py`; on the PC in `tests/crypto/host.sh`, on the
device in `cryptotest`): FIPS 197 AES, AES-GCM (McGrew and Viega's test
case 4 and every length to 70), RFC 8439's ChaCha20-Poly1305, SHA-384,
RFC 4231 HMAC, RFC 5869 HKDF, ECDSA P-256 and P-384 and RSA PKCS#1 and PSS
(2048 to 4096 bits) made with OpenSSL, each with a changed copy that must
fail, and **RFC 8448's 1-RTT trace**: the shared secret, every secret of
the key schedule, the traffic keys, the server's encrypted flight opened,
its RSA-PSS CertificateVerify and Finished checked, the client's Finished,
the application records of both sides opened and a replayed one refused.

## 3. /etc/net.conf

Read by netd when it starts (`/n/flash/etc/net.conf` to keep it; lines
written to `/net/ipifc` take effect at once; `#` starts a comment):

```
addr 192.168.7.2/24          the device's address (also: netd's argument, /etc/usb.conf's "net" line)
host 192.168.7.1             what the DHCP server gives the PC
dhcp on                      or off
listen tcp 22 /bin/ssh -D    the command started for each call (at most 4 listeners)
listen tcp 17013 raw /bin/cpu -R   raw: the call's bytes alone on the command's 0 and 1
listen tcp 564 raw /bin/exportfs -a -r /   the device's tree to callers with a listed key, encrypted (9p.md)
unlisten 564
```

A raw listener's `cpu -R` and `exportfs -r` encrypt the call (the key
exchange in the program, the records in netd: [`9p.md`](9p.md),
"Encryption between machines"); `-P` after them takes it in the clear.
`exportfs -n` (not raw: netd's frames) and a plain program behind a raw
listener (`raw /bin/cat`) are not encrypted.

Without the file: the address above, DHCP on, `listen tcp 22 /bin/ssh -D`
and `listen tcp 17013 raw /bin/cpu -R` (Plan 9's cpu port: `cpu -R`
refuses every call until `/etc/ssh/authorized_keys` lists a key, as ssh
does; [`9p.md`](9p.md), "cpu").

## 4. The protocols as implemented

* **Ethernet and ARP.** The link has one neighbour, the PC, so every frame
  goes to the PC's MAC (from `/net/ether0/ctl`, then from what it sends);
  ARP requests for the device's address are answered; no ARP cache is
  needed.
* **IPv4.** One address. Header checksums checked; fragments dropped (the
  MTU is 1500 and TCP's MSS keeps segments within it); the PC's broadcasts
  taken for DHCP only.
* **ICMP.** Echo answered (any size up to 1472 bytes); echo requests sent
  for `/net/icmp` (ping).
* **IPv6.** Link-local only, as pingd had it: neighbour solicitations for
  `fe80::` + EUI-64 of the MAC answered, ICMPv6 echo answered. No IPv6
  TCP or UDP.
* **UDP.** Datagrams of up to 1400 bytes (1021 to a program's stream);
  checksums made and checked. Nothing answers a closed port.
* **TCP.** The handshake both ways (SYN with an MSS option of 1460; the
  peer's MSS taken); a conversation's first sequence number, the port
  a call leaves from (49152 to 65535) and a DNS question's id and port are
  drawn from the random generator (section 7; since 2026-12-24: until then
  they could be worked out from the clock and the IP id of any packet); the peer's window respected (no window scaling: the device
  offers at most its 2 KB receive buffer); segments of at most half the
  send buffer, so that two are in flight and the PC's delayed ACK does not
  stall the stream; retransmission on a timer computed as RFC 6298 says
  (srtt, rttvar, Karn: no sample from a retransmitted segment; 1 s to
  start, at least 200 ms, doubling to 16 s), go-back-N from the first
  byte not acknowledged, fast retransmit on the third duplicate ACK; a
  zero window probed; FIN and RST both ways, the states of RFC 9293
  (TIME_WAIT 2 s: one point-to-point link); a connect fails after 5 SYNs,
  a conversation after 10 retransmissions of the same data. A segment
  that arrives out of order is dropped and a duplicate ACK sent (the
  sender retransmits; with one link reordering is rare). An ACK for every
  segment that carries data (no delayed ACK). No SACK, no timestamps, no
  Nagle, no urgent data.
* **DHCP server** (RFC 2131): DISCOVER gets an OFFER and REQUEST an ACK of
  `host` (192.168.7.1), with the mask, the server's address and a lease of
  a day: no router, no DNS server, so a PC that takes it changes nothing but
  the route to 192.168.7.0/24.

Several conversations at once: 4 on the Feather (TCP, UDP and ICMP
together; 8 on the boards with more RAM), each with a 2 KB send buffer and
a 2 KB receive buffer (4 KB on the others): `NET_*` in `boards/*/progs.ad`.
Callers of the listeners' ports hold at most three quarters of them
between them (6 of 8); a further call is refused until one ends. The rest
is the machine's own programs': callers that say nothing cannot keep the
owner from dialing out or asking a name (since 2026-12-24).

## 4a. The packet interface: /net/pkt (2026-12-25, emulator only)

A second way into the network beside the Ethernet of the USB cable: a
link that carries IP packets and nothing else, served by a program, as
Plan 9's `pkt` medium is. Its one user today is **pppd**, the phone's
mobile data ([`phone.md`](phone.md) 10a).

```
fd = open("/net/pkt", ORDWR)                    one program at a time
echo 'pkt 10.20.30.40 10.64.64.64 10.64.0.53 10.64.0.54' > /net/ipifc
                                                up: this end, the other end, DNS servers (optional)
read(fd)    a packet netd wants sent (the read waits for one)
write(fd)   a packet that arrived
echo 'pkt off' > /net/ipifc                     down; closing the file does the same
```

While it is up it is the **default route**: what is not for the
Ethernet's own network (192.168.7.0/24) leaves through it, from its
address, and the names nobody else resolves are asked of its DNS server
(a `dns=` line of `/etc/ndb` still wins). A packet is 1024 bytes at most
(one message of this file server); TCP offers a segment size of 984 on
that route. Two packets wait for the program's next read (`NET_PKTQ`), a
third is dropped and counted (`/net/ipifc`: `pkt ADDR peer ADDR mtu 1024
in N out N dropped N`). When the interface goes down its TCP
conversations end. `netd -p` runs without `/net/ether0`, for a tablet
whose USB port offers no network: pppd starts it so when no netd runs.
What arrives is worked on where it lies in the 9P request (the frame
buffer is a pointer now), so the interface costs the queue and 1.6 KB of
code and no second frame buffer.

## 5. The tools

* `ping [-c COUNT] [-s SIZE] [-i MS] ADDRESS`: times in the system's 10 ms
  ticks (`<10 ms` on this link).
* `nc [-u] [-v] [-t BYTES] ADDRESS PORT`, `nc -l [-u] [-v] PORT`: standard
  input out, what comes in to standard output; at the end of standard input
  a TCP nc says it is done (FIN) and reads on until the peer is too. `-t`
  sends a pattern instead and `-v` reports the rate. In the background give
  it `< /dev/null`: its standard input is otherwise the console, whose
  keystrokes it would take.
* `exportfs -n [DIR]`: a listener's command (`listen tcp 564 /bin/exportfs
  -n /`); Linux: `mount -t 9p -o trans=tcp,port=564,version=9p2000
  192.168.7.2 /mnt` (needs root on the PC; `tools/hm9p.py --tcp
  192.168.7.2:564 --raw ls /` does not). **No authentication**: whoever
  reaches the port has DIR. Not on by default.

## 6. SSH

`ssh` is one program (37.9 KB of flash): the server is `ssh -D`, started by
netd's listener for each call; the client is `ssh [-i KEY] [-p PORT] [-l
USER] [USER@]ADDRESS [COMMAND]`.

* **Algorithms, only these**: key exchange `curve25519-sha256` (RFC 8731;
  also its `@libssh.org` name) with OpenSSH's strict key exchange
  (`kex-strict-s/c-v00@openssh.com`: sequence numbers restart at NEWKEYS,
  nothing else is allowed during the first exchange: the Terrapin attack's
  fix); host and user keys `ssh-ed25519`; cipher
  `chacha20-poly1305@openssh.com`; no compression. OpenSSH 10 picks these
  when talking to it (it notes that the exchange is not post-quantum).
* **Server**: public keys only, from `/etc/ssh/authorized_keys` (lines
  `ssh-ed25519 AAAA... comment`: the host owner; `user=none ssh-ed25519
  AAAA... comment`: the session is the user `none`'s, since 2026-12-12,
  [`users.md`](users.md); other types and options are ignored); any
  user name; no passwords, no keyboard-interactive. A query for a key is
  answered (PK_OK), so OpenSSH tries the right one first; 10 tries per
  connection; 120 s from the call to a completed login (OpenSSH's
  LoginGraceTime; since 2026-12-24: until then a caller that said nothing
  kept its call, and one of netd's conversations, for ever), then 300 s to
  open a session. `authorized_keys` is read by lines to its end (the same
  reader as 9P's and cpu's, `lib/auth9p.ad`; the first 1599 bytes only
  until 2026-12-24). One session channel: `pty-req`
  (output line ends become CR LF), `shell` (hamsh on two pipes, as Flick's
  terminal runs it; without a `pty-req` before it, `ssh -T`, the shell is
  not on a terminal and runs what it is sent as a script's lines, without
  a prompt: handbook 8.6d), `exec` (`hamsh -c COMMAND`, which prints nothing of its
  own; a command of up to 3800 bytes, whole: a longer one, or one with a
  NUL in it, is not run, no part of it: the reason goes out on the
  error stream and the exit status is 126, the way a command that fails
  tells its caller (the request itself is taken: OpenSSH drops a
  channel's output when a request fails);
  until 2026-12-24 a command was cut at 299 bytes without a word and what
  was left was run), `signal` and Ctrl-C in the data (both interrupt what the session's
  shell runs: a note to each of its children), `exit-status` sent when the
  shell ends. The channel's window is 2 MB in packets of up to 4096 bytes
  (2048 and 1024 until 2026-12-24: the peer waited for a window adjust
  after every kilobyte), the shell's output goes in packets of up to 4000.
  A connection that ends while the shell still runs (the PC's
  ssh killed, the link gone, the channel closed) gives the note `hangup`
  to everything the shell started, its children and theirs, and to the
  shell, as a closing terminal does (since 2026-12-24, emulator only;
  until then to the shell alone, and its command ran on without a
  parent). Global requests (`hostkeys-00@openssh.com`, ...) refused
  politely; no forwarding, no X11, no agent, one subsystem (`sftp`: section
  2b; it needs no pty), no
  rekeying (OpenSSH asks for it after gigabytes: the session would end).
* **Client**: the device's key is `/etc/ssh/id_ed25519` (`ssh -k` makes it
  and prints the public line for the server's `authorized_keys`); a
  server's host key is taken into `/etc/ssh/known_hosts` the first time
  (`[host]:port` for a port other than 22, as OpenSSH writes it) and must
  match after (`THE HOST KEY HAS CHANGED`: no connection). The file is
  also where `mount` keeps its 9P servers' keys ([`9p.md`](9p.md)); both
  use one reader (`lib/knownhosts.ad`), which reads it by lines to its end
  and adds a new line behind the last: it may be of any size. (Until
  2026-12-24 ssh read its first 1200 bytes and added nothing past 1000,
  and said `host key taken` when it had not: with a dozen lines in the
  file a new host was never pinned; `mount` kept nothing past 2400.) With no command
  it asks for a pty and a shell; what is typed goes out as it is typed,
  Ctrl-C at the console is sent along (a note handler), `~.` after a line
  end leaves. The exit status is the remote command's.
* **Files** (in `/etc/ssh`, which is on the flash when `/n/flash/etc`
  exists): `host_ed25519` (the host key: the seed and the public key in
  hex), `authorized_keys`, `id_ed25519`, `known_hosts`, `seed` (section 7).

**Security notes.** On by default when the `net` function is up: the ssh
server on port 22 (refuses everyone until `authorized_keys` names a key)
and the DHCP server; nothing else listens. The host key and the client key
are files: whoever has the console, the flash (MTP, 9P, `exportfs`) or a
login can read them; there are no users or permissions on this system. The
link is USB, point to point: only the PC it is plugged into can reach the
device, and the PC can only reach the device (no routing). Constant-time
code where the arithmetic is secret: the X25519 ladder and Ed25519 signing
(TweetNaCl's discipline), Poly1305's final reduction, tag comparison; key
material on the stack is not wiped.

## 7. Random numbers

The kernel's **`/dev/random`** gives a process the chip's hardware
generator: on the Feather the nRF52840's RNG with bias correction on
(`CONFIG.DERCEN`; `soc/nrf52/rng.ad`), on the Teensy 4.1 the RT1062's TRNG
(`soc/imxrt1062/trng.ad`). A read returns the bytes asked for and never
ends a stream (`head -1 /dev/random | od`, not `cat`); the generator runs
only while a read waits for it. On the Feather a byte takes about 136 us
(7.3 KB/s measured), so 64 bytes are some 9 ms of polling in the kernel. A
wait that runs out (no generator, as in an emulator without one) ends the
read short; nothing at all is the error -5. Kernel code: +248 bytes on the
Feather (its room below the `/bin` window was then 4,344 bytes; 51,696
since the compiler is given `-Oz` too: `boards/feather-nrf52840.md`), +368
bytes on the Teensy.

`lib/crypto/rand.ad` puts everything into one SHA-512 pool: 64 bytes of
`/dev/random` first, then what a program can reach without it, still
gathered as extra input: 768 conversions of the supply voltage by the ADC
in raw 14-bit mode with the shortest acquisition time (`/dev/adc/vdd`; the
converter's noise moves the low bits; its settings are put back), the
clock between them, the process id, and the seed file of the last run
(`/etc/ssh/seed`). A ChaCha20 stream is keyed from the pool's hash and
re-keyed after every use; a fresh seed is written back at once. Without
`/dev/random` (a board that has none, or a read that fails) the rest is the
pool as before; a weak or broken generator cannot make the pool weaker than
the other sources alone. Each SSH session also stirs in the exchange's
public values (unique, not secret). `ssh -K` warns when neither
`/dev/random` nor the ADC gave anything. The host key is made from this at
the first login.

**Who draws from it.** Everything that needs a number nobody else may
guess takes it from `lib/crypto/rand.ad`, seeded as above when the program
starts: ssh (the host key, each session's key exchange, padding), netd (a
TCP conversation's first sequence number, the port a call leaves from, a
DNS question's id), TLS (the key share and the client random), the
authenticated 9P of `cpu` and `exportfs -a`. A program seeds once and
re-keys its stream after every use; it does not go back to `/dev/random`
later (netd runs for days on its first 64 bytes: 512 bits).

**What each board has.**

| board | `/dev/random` | what a program's pool holds |
|--|--|--|
| Teensy 4.1 | the RT1062's TRNG: 512 bits a generation, von Neumann corrected, the chip's statistical checks on (a failed check, `ERR`, restarts it). The driver takes a generation whole with interrupts masked (two readers never share words), refuses one whose sixteen words are equal or the last one's again, and gives up after four such: the read is then short, or -5 | 64 TRNG bytes, the clock, the process id, the seed file on the flash |
| QEMU boards (`qemu-mps2`, `qemu-m4`, `qemu-m33`), the kit emulator | **none** | **the clock, the process id and the seed file only: guessable.** Keys made in an emulator are for tests; nothing made there should guard anything |

A board without the file says so once at boot, in `/dev/kmesg` (not on
the console): `random: this board has no hardware generator ...`. On the
Teensy the driver says which it is the first time it is read, and again
whenever that changes: `random: the TRNG works: 512 bits taken, checked`
or `random: the TRNG gave nothing: MCTL 0x..., errors ..., unchanging
blocks ...` (then the programs that started since have the clock and the
seed file only, as on an emulator: restart them once it works). To look:
`head -c 64 /dev/random | od` twice (two different lines of bytes, no run
of zeros), then `grep random: /dev/kmesg`. **The TRNG driver has only run
against a register model so far** (`tests/imxrt/models/trng_model.ad`).

## 8. Memory and flash (Feather)

| program | flash | RAM while it runs |
|--|--|--|
| netd | 25.9 KB (28.9 KB with `/net/cs` and `/net/dns`, 2026-12-04) | a 28 KB block (24.5 KB of buffers: 4 conversations x 4 KB, two frames, 9P; its reader thread's 1 KB stack area; its own stack 2.5 KB, of which 1,744 bytes were used in the Renode run) |
| netrx | gone (2026-12-03) | it was a 3.5 KB block, a pipe and a process slot |
| ssh (`-D`, a session) | 37.9 KB | 20 KB, plus the session's hamsh (28 KB at its prompt) |
| nc, ping | 6.5 KB, 6.3 KB (2026-12-04: names through `/net/cs`) | 4 to 8 KB |
| csquery, dnsquery | 1.8 KB, 1.9 KB | 4 KB |
| exportfs (`-n` added) | 12.7 KB (+1.3) | 12 KB |
| srv (2026-12-04: network mounts) | 11.5 KB | while it runs: the program with a 6 KB stack; a mounted tree: 3 KB of kernel heap, no process |
| cpu (2026-12-04) | 16.5 KB | an 8 KB block, plus the session's hamsh (28 KB) ([`9p.md`](9p.md), "Network mounts and cpu": the kernel heap is then nearly full) |

The kernel: no code added by the network work (`/dev/random`, section 7,
came later: 248 bytes); its heap gives each process a 3.5 KB kernel
stack and each pipe 1 KiB. netd, netrx and their pipes took 9 KB of it; with
the reader thread instead of netrx (2026-12-03) netd takes 7.5 KB (two kernel
stacks, netd's ProcExt, the thread's error string), 1.5 KB less, and the
program arena 3.5 KB less; a
conversation with a stream 2 KB more; an ssh session (sshd, hamsh, a
command, four pipes) about 15 KB. With netd up, an ssh session and a
command, the kernel heap had 10 KB free, of which files in `/` may not take
the last 8 (`KernelReserve`): writing more than a few KB to `/tmp` then
fails with "no space". **In an ssh session one command at a time works; a
pipeline of two programs usually does not**: with netd, netrx (now its thread), the ssh
server and the session's hamsh running, about 8 KB of kernel heap is left,
and two more processes (3.5 KB of kernel stack each) and a pipe do not fit
(`ls /bin | wc` there: "OUT OF MEMORY (ENOMEM) loading /bin/wc"; on the
console, with no session, it works). Making room would mean smaller kernel
stacks or a kernel heap that is not shared with files: kernel work, not
done here. The Teensy has room. The overflow part ends at 0xDF448, 3.0 KB
below the end of the `/bin` window (0xE0000).

## 9. On the real Feather, 2026-12-03

The branch build, installed with `tools/hmflash.py` (trial, confirmed);
this Linux PC (OpenSSH 10.0p2, OpenBSD nc, NetworkManager), no root, a
NetworkManager connection that was not saved and was deleted afterwards.

* `ssh -T`: the known-answer subset (13 checks) passes on the chip; times:
  X25519 400 ms, Ed25519 signing 680 ms, verifying 1360 ms (at -Oz, clang
  only).  With the compiler given `-Oz` too (every function `minsize`,
  2026-12-03): 410, 710 and 1430 ms; a login 3.75 -> 4.08 s
  ([`boards/feather-nrf52840.md`](boards/feather-nrf52840.md), layout).
* `usb set serial net`: netd starts; the PC's DHCP client (NetworkManager,
  `ipv4.method auto`) is given 192.168.7.1/24, server 192.168.7.2, lease
  86400, no gateway: only `192.168.7.0/24 dev enx02df068b3e18` is added.
* `ping 192.168.7.2`: 0% loss, 1.0 to 1.9 ms; `-s 1400` 8.8 ms; `ping -6
  fe80::4df:6ff:fe8b:3e18%enx...` 1.2 to 2.0 ms.
* `ssh -i KEY hamnix@192.168.7.2 'echo hello; uname -a; exit 7'`: OpenSSH's
  `-v` shows `kex: algorithm: curve25519-sha256`, `host key algorithm:
  ssh-ed25519`, `chacha20-poly1305@openssh.com MAC: <implicit>`,
  `Authenticated ... using "publickey"`; the output, and exit status 7.
  The first login made the host key; a login takes 3.7 to 4.7 s (most of
  it the crypto). `ssh -tt`: hamsh's prompt and line editor, `ps`, `exit`
  (status 0); Ctrl-C ends a running `sleep 30` at once.
* Through ssh: `cat /bin/hamsh` (172,396 bytes) identical to the file, 137
  KB/s after the login; 60,000 random bytes into `wc -c` counted exactly, 99
  KB/s; `seq 1 6000` exact.
* The device's client: `ssh -l nobody 192.168.7.1` against the PC's own
  sshd (port 22, its configuration untouched): the key exchange and host
  key check pass (the fingerprint taken, SHA256:+gUeVk...QM, is the PC's
  ed25519 host key), the key is refused as it must be. Against a sshd run
  as the user in a scratch directory (loopback only, reached through a small
  relay on 192.168.7.1:2222): `ssh -p 2222 -l david 192.168.7.1 'echo ...;
  exit 3'` prints and returns 3; a shell (Debian's login banner, `tty`
  says `/dev/pts/4`), Ctrl-C at the device's console stops a remote `sleep
  30`, `exit` comes back to hamsh.
* nc: PC to device, 200,000 bytes, 300 KB/s (device's `nc -v`: 200000
  received in 660 ms); device to PC, `cat /bin/hamsh | nc 192.168.7.1
  9001`: 172 KB in 0.5 s, 345 KB/s, in order.
* 9P over TCP: `listen tcp 564 /bin/exportfs -n /` written to
  `/net/ipifc`; `hm9p.py --tcp 192.168.7.2:564 --raw ls / -- cat ...`:
  the listing and the files; a 4000-byte file put and got back identical.
* Not on the board, because this PC's firewall (sg-firewall, a "public"
  profile on new links) drops what it did not start except for programs it
  allows: ping from the device (no echo reply comes back; the PC's ICMP
  counters do not move), and calls to ports nobody allowed (no reset comes
  back). Both work in the emulator. The firewall was not changed.

### 2026-12-03: /dev/random

The branch `rng`, installed with `tools/hmflash.py` (trial, confirmed).
`ls /dev` lists `random`. `head -40 /dev/random | od` twice on the console
(17,360 bytes) and `head -200 /dev/random` through ssh (53,706 bytes, 7.3
KB/s after the login): every byte value present, chi-square over the 256
values 251.5 and 212.3 (255 degrees of freedom), a fraction of one bits of
0.502 and 0.501, serial correlation -0.001, no 8- or 16-byte block seen
twice, zlib does not shrink it. ssh with a throwaway key (deleted from
`/etc/ssh` afterwards): `curve25519-sha256`, `ssh-ed25519`, publickey,
the output and exit status 7, a login in 3.7 s as before; the seed file
changes with every run.

## 10. Tests

| lane | what |
|--|--|
| `make test` (section 2) | the crypto's known-answer tests on the PC (`tests/crypto/host.sh`: lib/crypto compiled by Adder's LLVM lane for x86-64; RFC 6234, 7748, 8032, 8439 vectors and an OpenSSH packet, generated against OpenSSL; for TLS, lib/tls/tlskat.ad: FIPS 197 AES, AES-GCM, RFC 8439's AEAD, SHA-384, RFC 4231 HMAC, RFC 5869 HKDF, ECDSA P-256 and P-384, RSA PKCS#1 and PSS up to 4096 bits, and RFC 8448's trace, section 2c); TweetNaCl's files as recorded |
| `make test-m4` (section 8) | `cryptotest`, the whole known-answer set, TLS's too, in the shell session on QEMU's Cortex-M4F |
| `make test`, `make test-m4` (section 11k) | `tests/net/tls_test.py`: hget https:// against OpenSSL's s_server (section 2c) |
| `make test-nrf52` | `tests/nrf52/net_test.py` in Renode: the Feather image, frames through the USB controller model (ARP, ping, DHCP, a reset for a closed port, two calls at once into `nc -l` with a lost segment and two out of order, a call out with retransmission against a small window and MSS, UDP both ways, ping from the device, `/net`'s files; names: the script is the DNS server on 192.168.7.1, with A answers, NXDOMAIN and silence: `/etc/ndb`, `csquery`, `dnsquery`, the cache, `nc new.test hm-echo` and `ping pc`; 51 checks); `usb_fn_test.py` with netd in pingd's place. The same script runs against the Teensy's image (`make test-teensy`, step `usbsys`). It never reaches a real network |
| `make test-nrf52`, `make test-teensy` | `/dev/random`: two reads through Renode's RNG model (`renode_robot`); the TRNG driver against a register model in `tests/imxrt/drvtest.sh` (six checks: set-up, word order, a block boundary, continuing a block, ERR, a dead TRNG) |
| the device | `ssh -T`: one vector of each primitive, and their times |

## 11. Not done

* **Wi-Fi** (version 2), and the **Teensy's USB controller driver**, without
  which the Teensy has no `/net/ether0` (its build has every program).
* IPv6 beyond link-local echo; DNS beyond A records (section 2a); routing beyond the link; window
  scaling, SACK, keeping out-of-order segments; loopback (a conversation to
  the device's own address); UDP listeners with many peers.
* SSH: rekeying, forwarding, sftp/scp, RSA or ECDSA keys, agent.
* The 9P data file's 30 s limit. (Plain programs as listeners: raw
  streams, 2026-12-04.)
