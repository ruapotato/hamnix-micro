#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""users_test.py BUILD_DIR MACHINE

Users and permissions (docs/users.md): the host owner and the user none.

  1  the build's card.  The host owner's listings show true owners and
     modes; it makes files, a private one, a stand-in for the host key,
     starts a process, posts a name in /srv.  A shell started at the
     console becomes none (echo none > /dev/user) and tries each forbidden
     thing: the owner's private file, writing, removing and renaming the
     owner's files, /etc, /etc/ssh, /dev/flash and the other devices, the
     clock, the owner's process (kill, ctl, fd, trace), halt, the
     runlevel, the card, the posted name; and what it may do: its own
     files in /tmp, world-readable files, the programs.  usertest (in
     /bin) tries what a shell cannot: system calls, and /fd names bound to
     files it may not open.  Back in the owner's shell: everything of the
     owner's is as it was, the system is up, the owner removes none's
     files and ends its process, and none's private file is not the
     owner's to read.
     Then the flash file system: mkflashfs, files with modes, a file made
     by none in a directory opened to it; the chip is saved
  2  a new emulator with that chip: owners and modes are the records'
  3  a chip built on the PC by tools/norfs.py, whose records have no
     owner or mode (as every chip written before 2026-12-12): the files
     are the host owner's and private until chmod

Exit status 0 if every check passed."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import runlevel_card as rc  # noqa: E402  (its Run: an emulator with a card and a shell)

B = sys.argv[1]
W = os.path.join(B, "users")
rc.W = W
FLASH_BASE, FLASH_SIZE = 0x20100000, 0x100000      # the flash chip's model (boards/mps2_an500/devices.ad)
DENIED = "permission denied"
fails = 0


def check(cond, msg):
    global fails
    print(("[users] ok: " if cond else "[users] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def out(o):
    return [l for l in o.split("\n") if l and not l.startswith("hamsh$ ") and l != "0 0 0"]


def stop(r, save=None):
    """The emulator stopped where it stands; the flash chip's memory saved."""
    q = socket.socket(socket.AF_UNIX)
    q.connect(r.sock)
    f = q.makefile("rw")
    f.readline()

    def cmd(c, **a):
        f.write(json.dumps({"execute": c, "arguments": a}) + "\n")
        f.flush()
        while True:
            x = json.loads(f.readline())
            if "return" in x or "error" in x:
                return x
    cmd("qmp_capabilities")
    cmd("stop")
    x = {"return": 0}
    if save:
        x = cmd("pmemsave", val=FLASH_BASE, size=FLASH_SIZE, filename=os.path.abspath(save))
    try:
        cmd("quit")
    except Exception:
        pass
    q.close()
    r.tr.proc.wait(timeout=20)
    return "return" in x


def modes(lines):
    """ls -l lines -> {name: (mode, owner)}"""
    d = {}
    for l in lines:
        m = re.match(r"^([d-][rwx-]{9}) (\S+) \d+(?: \w{3} [ \d]\d [ \d:]{5})?\t(.+)$", l)
        if m:
            d[m.group(3)] = (m.group(1), m.group(2))
    return d


def main():
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(W, exist_ok=True)
    chip1 = os.path.join(W, "chip-after-run1.img")

    print("[users] --- run 1: the host owner, then a shell that becomes none", flush=True)
    r = rc.Run(os.path.join(B, "sd.img"))

    def sh(cmd, timeout=90):
        return out(r.sh(cmd, timeout))

    o = sh("cat /dev/user /dev/hostowner")
    check(o == ["hmicro", "hmicro"], "the console's shell is the host owner's: /dev/user and /dev/hostowner say hmicro (%r)" % o)
    d = modes(sh("ls -l /dev")) | modes(sh("ls -l /")) | modes(sh("ls -l /proc/self")) | modes(sh("ls -l /etc"))
    want = {"flash": "-rw-------", "flashctl": "-rw-------", "kmesg": "-rw-------", "console": "-rw-------", "null": "-rw-rw-rw-", "user": "-rw-rw-rw-",
            "time": "-rw-r--r--", "timezone": "-rw-r--r--", "ticks": "-rw-r--r--", "hostowner": "-rw-r--r--", "tmp": "drwxrwxrwx", "etc": "drwxr-xr-x",
            "bin": "dr-xr-xr-x", "note": "--w-------", "ctl": "-rw-------", "mem": "-r--------", "fd": "-r--------", "syscall": "-r--------",
            "ns": "-r--r--r--", "passwd": "-rw-r--r--"}
    bad = {k: d.get(k) for k, v in want.items() if d.get(k) != (v, "hmicro")}
    check(not bad, "ls -l shows what is enforced: devices are the host owner's alone but null, user, the clock; /tmp is everybody's to write; "
          "a process's note, ctl, mem, fd, syscall are its user's (%r)" % bad)
    o = sh("ls -l /sd")
    cd = modes(o)
    check(cd and all(v[1] == "hmicro" and v[0][4:] == "------" for v in cd.values()), "the card (FAT keeps no owners or modes) is the host owner's, whole: %r" % sorted(cd.items())[:2])
    sh("echo secret > /tmp/own600 ; chmod 600 /tmp/own600 ; echo pub > /tmp/own644 ; mkdir /tmp/owndir ; echo in > /tmp/owndir/f")
    sh("mkdir /etc/ssh ; echo seed > /etc/ssh/host_ed25519 ; chmod 600 /etc/ssh/host_ed25519 ; echo keys > /etc/ssh/authorized_keys")
    d = modes(sh("ls -l /tmp")) | modes(sh("ls -l /etc/ssh"))
    check(d.get("own600") == ("-rw-------", "hmicro") and d.get("own644") == ("-rw-r--r--", "hmicro") and d.get("owndir") == ("drwxr-xr-x", "hmicro")
          and d.get("host_ed25519") == ("-rw-------", "hmicro") and d.get("authorized_keys") == ("-rw-r--r--", "hmicro"),
          "files the owner makes are its own, rw-r--r-- (a directory rwxr-xr-x); chmod 600 makes one private (%r)" % sorted(d.items()))
    o = sh("chmod 9 /tmp/own644 ; echo c1-$status ; chmod 644 /dev/null ; echo c2-$status ; chmod 600 /sd/DOCS ; echo c3-$status ; chmod 644 /tmp/nothing ; echo c4-$status")
    check([l for l in o if re.match(r"^c\d-", l)] == ["c1-1", "c2-1", "c3-1", "c4-1"] and "no mode of its own" in "\n".join(o),
          "chmod refuses a mode that is not octal, a device, a file of the card, a name that is not there (%r)" % o)
    m = re.search(r"^\[\d+\] (\d+)$", "\n".join(sh("sleep 600 &")), re.M)
    opid = m.group(1) if m else "0"
    o = sh("srv /dev/eia1 t9 ; echo srv-$status ; ls -l /srv")
    check(m is not None and "srv-0" in o and modes(o).get("t9") == ("-rw-------", "hmicro"), "the owner starts a process (%s) and posts a name in /srv, which is its own: %r" % (opid, o))

    # ---- a shell at the console that becomes none
    r.tr.write(b"hamsh\r")
    r.tr.read_until(b"hamsh$ ", 30)
    o = sh("echo none > /dev/user ; echo u-$status ; cat /dev/user ; echo hmicro > /dev/user ; echo back-$status ; cat /dev/user")
    check(o[:2] == ["u-0", "none"] and "back-1" in o and o[-1] == "none" and "only none can be written, and none is for good" in "\n".join(o),
          "echo none > /dev/user: the shell is none; the owner's name written there is refused, it stays none (%r)" % o)

    def refused(cmd, what, word=DENIED):
        o = sh(cmd + " ; echo st-$status")
        # (a redirection the shell could not open says "redirect: cannot
        # open output file: permission denied", ls "ls: PATH: permission
        # denied": 2026-12-12, until then the shell's and ls's own words)
        t = "\n".join(o)
        ok = bool(o) and o[-1] != "st-0" and o[-1].startswith("st-") and word in t
        check(ok, "none: %s: refused (%r)" % (what, o[-3:]))
        return ok

    refused("cat /tmp/own600", "reading the owner's private file")
    refused("echo x > /tmp/own644", "writing the owner's file anew")
    refused("echo x >> /tmp/own644", "appending to the owner's file")
    refused("rm /tmp/own644", "removing the owner's file from /tmp (everybody writes /tmp; a name is removed by its owner)", "")
    refused("mv /tmp/own644 /tmp/zz", "renaming the owner's file in /tmp", "")
    refused("rm /tmp/owndir/f", "removing a file in the owner's directory", "")
    refused("echo y > /tmp/owndir/new", "making a file in the owner's directory")
    refused("mkdir /tmp/owndir/d", "making a directory in the owner's directory", "")
    refused("cat /etc/ssh/host_ed25519", "reading the host key")
    refused("echo k >> /etc/ssh/authorized_keys", "adding a key to authorized_keys")
    refused("echo k > /etc/ssh/authorized_keys", "writing authorized_keys anew")
    refused("rm /etc/ssh/authorized_keys", "removing authorized_keys", "")
    refused("echo x > /etc/ssh/mine", "making a file in /etc/ssh")
    refused("echo x > /etc/newfile", "making a file in /etc")
    refused("echo x > /rootfile", "making a file in /")
    refused("mkdir /rootdir", "making a directory in /", "")
    refused("mkdir /etc/newdir", "making a directory in /etc", "")
    refused("echo x >> /etc/passwd", "appending to /etc/passwd")
    refused("chmod 666 /etc/passwd", "chmod of the owner's file", "not the file's owner")
    refused("echo x > /dev/flash", "writing the flash chip")
    refused("cat /dev/flash", "reading the flash chip")
    refused("echo check > /dev/flashctl", "the flash's control file")
    refused("cat /dev/kmesg", "reading the kernel's messages")
    refused("echo x > /dev/console", "writing /dev/console")
    refused("echo x > /dev/keys", "the keyboard's device file")
    refused("echo 1800000000 > /dev/time", "setting the clock through /dev/time")
    refused("echo UTC0 > /dev/timezone", "setting the time zone")
    refused("date -s @1800000000", "date -s", "")
    refused("kill %s" % opid, "ending the owner's process", "")
    refused("echo kill > /proc/%s/ctl" % opid, "the owner's process's ctl file")
    refused("cat /proc/%s/fd" % opid, "the owner's process's descriptors")
    refused("trace -p %s" % opid, "tracing the owner's process", "")
    refused("halt", "halt", "only the host owner")
    refused("ls /sd", "listing the card: ls: /sd: permission denied", "ls: /sd: " + DENIED)
    refused("ls -l /sd", "a long listing of the card", "ls: /sd: " + DENIED)
    refused("echo x > /dev/flashctl", "writing the flash's control file: the shell says why", "echo: redirect: cannot open output file: " + DENIED)
    refused("cat < /dev/flash", "a redirection from the flash chip", "cannot open /dev/flash for reading: " + DENIED)
    refused("cat /sd/DOCS/HELLO", "reading a file of the card")
    refused("echo x > /sd/n.txt", "making a file on the card")
    refused("mount /srv/t9 /n/x", "mounting the name the owner posted in /srv", "")
    o = sh("init 5 ; echo i-$status")
    check("i-1" in o and DENIED in "\n".join(o), "none: init 5 (the service supervisor): refused (%r)" % o)

    o = sh("cat /tmp/own644 ; grep -c none /etc/passwd ; cat /dev/time | wc -l ; ls /bin | grep -c usertest ; echo a-$status")
    check(o == ["pub", "1", "1", "1", "a-0"], "none reads what everybody may read: the owner's rw-r--r-- file, /etc/passwd, the clock, /bin (%r)" % o)
    o = sh("echo mine > /tmp/nf ; echo more >> /tmp/nf ; cat /tmp/nf ; chmod 600 /tmp/nf ; mkdir /tmp/nd ; echo x > /tmp/nd/in ; echo y > /tmp/nf2 ; rm /tmp/nf2 ; mv /tmp/nd/in /tmp/nd/out ; echo w-$status ; ls /tmp/nd")
    d = modes(sh("ls -l /tmp"))
    check(o == ["mine", "more", "w-0", "out"] and d.get("nf") == ("-rw-------", "none") and d.get("nd") == ("drwxr-xr-x", "none") and "nf2" not in d,
          "none makes, appends to, renames, removes and chmods its own files in /tmp; they are none's (%r %r)" % (o, d.get("nf")))
    m = re.search(r"^\[\d+\] (\d+)$", "\n".join(sh("sleep 500 &")), re.M)
    npid = m.group(1) if m else "0"
    o = sh("usertest %s /tmp/own644 t9" % opid, 180)
    ok_lines = [l for l in o if l.startswith("user ok: ")]
    took = re.search(r"by number at /fd/9: (\d+) took a write, (\d+) a read", "\n".join(o))
    check("user: all checks passed" in o and len(ok_lines) >= 15 and not [l for l in o if "FAIL" in l],
          "usertest as none: %d system-call checks pass (halt, suspend, the supervisor, setpgid, waitpid, /proc/PID/*, /etc, chmod, srv_open, "
          "a file opened for reading and written through /fd/9) (%r)" % (len(ok_lines), [l for l in o if "FAIL" in l][:3]))
    # every device number bound at /fd/9: what took a write or a read must
    # be the files ls -l shows as everybody's (plus the console's two names
    # are not among them: this shell holds the console, the device file
    # /dev/console it may not use)
    dv = modes(sh("ls -l /dev"))
    pub_w = sorted(k for k, v in dv.items() if v[0][0] == "-" and v[0][8] == "w")
    pub_r = sorted(k for k, v in dv.items() if v[0][0] == "-" and v[0][7] == "r")
    check(took is not None and int(took.group(1)) == len(pub_w) and int(took.group(2)) == len(pub_r),
          "usertest: of every device file bound by its number, only those everybody may write took a write (%s: %s) and only those everybody may read a read (%s: %s)"
          % (took and took.group(1), pub_w, took and took.group(2), pub_r))
    r.tr.write(b"exit\r")
    r.tr.read_until(b"hamsh$ ", 30)

    # ---- the owner again
    o = sh("cat /dev/user ; cat /tmp/own600 /tmp/own644 /tmp/owndir/f /etc/ssh/host_ed25519 /etc/ssh/authorized_keys ; ls /tmp/owndir /etc/ssh ; grep -c . /etc/passwd")
    rl = sh("runlevel")
    check(o == ["hmicro", "secret", "pub", "in", "seed", "keys", "/tmp/owndir:", "f", "/etc/ssh:", "authorized_keys", "host_ed25519", "2"] and rl[-1:] == ["runlevel 3"],
          "back in the owner's shell: it is the owner's, and every file of the owner's is as it was (%r)" % o)
    o = sh("cat /tmp/nf ; echo r-$status ; echo x >> /tmp/nf ; echo w-$status ; kill %s ; echo k1-$status ; kill %s ; echo k2-$status ; rm /tmp/nf ; rm -r /tmp/nd ; echo rm-$status ; ls /tmp | grep -c '^n'" % (npid, opid))
    check("r-0" not in o and "w-1" in o and DENIED in "\n".join(o) and "k1-0" in o and "k2-0" in o and "rm-0" in o and "0" in o,
          "the owner is no superuser: none's private file is not its to read or write; but it ends none's process and its own (which none could not), "
          "and removes none's files and none's directory with what is in it (the owner may remove any name) (%r)" % o)
    check("PUTC-LEAK" not in bytes(r.tr.log).decode("latin-1"), "bytes none sent to the console past its descriptors (putc) were dropped")

    # ---- the flash file system: owners and modes in its records
    def as_none(cmd):
        return sh("hamsh -c 'echo none > /dev/user ; %s ; echo st-$status'" % cmd)
    o = sh("mkflashfs ; echo mk-$status ; echo private > /n/flash/of ; chmod 600 /n/flash/of ; echo public > /n/flash/pub ; mkdir /n/flash/open ; chmod 777 /n/flash/open ; mkdir /n/flash/d")
    check("mk-0" in o, "mkflashfs on the blank chip (%r)" % o[-2:])
    o = as_none("cat /n/flash/pub ; cat /n/flash/of ; echo x > /n/flash/nn ; echo fromnone > /n/flash/open/nf ; cat /n/flash/open/nf ; rm /n/flash/pub ; chmod 644 /n/flash/of")
    t = "\n".join(o)
    check(o[:1] == ["public"] and "fromnone" in o and "cannot open /n/flash/of: " + DENIED in t and "redirect: cannot open" in t and "rm: cannot remove /n/flash/pub" in t
          and "not the file's owner" in t,
          "flash, as none: the public file read; the private one, a new file in the owner's directory, removing and chmod of the owner's file refused; "
          "a file made in the directory the owner opened (%r)" % o)
    fl = modes(sh("ls -l /n/flash")) | modes(sh("ls -l /n/flash/open"))
    wantf = {"of": ("-rw-------", "hmicro"), "pub": ("-rw-r--r--", "hmicro"), "open": ("drwxrwxrwx", "hmicro"), "d": ("drwxr-xr-x", "hmicro"), "nf": ("-rw-r--r--", "none")}
    check({k: fl.get(k) for k in wantf} == wantf and "nn" not in fl, "flash: ls -l shows the records' owners and modes (%r)" % sorted(fl.items()))
    o = sh("echo more >> /n/flash/of ; cat /n/flash/of ; mv /n/flash/pub /n/flash/pub2 ; ls -l /n/flash")
    fl2 = modes(o)
    check(o[:2] == ["private", "more"] and fl2.get("of") == ("-rw-------", "hmicro") and fl2.get("pub2") == ("-rw-r--r--", "hmicro"),
          "flash: a file keeps its mode when it is written again and when it is renamed (%r)" % sorted(fl2.items()))
    r.tr.write(b"echo sync-point\r")
    r.tr.read_until(b"hamsh$ ", 30)
    check(stop(r, chip1), "the emulator stopped; the flash chip's memory saved")

    print("[users] --- run 2: a new emulator with that chip", flush=True)
    r = rc.Run(None, more=["-device", "loader,file=%s,addr=0x%x" % (chip1, FLASH_BASE)])

    def sh(cmd, timeout=90):                    # noqa: F811
        return out(r.sh(cmd, timeout))
    fl = modes(sh("ls -l /n/flash")) | modes(sh("ls -l /n/flash/open"))
    wantf = {"of": ("-rw-------", "hmicro"), "pub2": ("-rw-r--r--", "hmicro"), "open": ("drwxrwxrwx", "hmicro"), "d": ("drwxr-xr-x", "hmicro"), "nf": ("-rw-r--r--", "none")}
    check({k: fl.get(k) for k in wantf} == wantf, "after a restart the flash's files have the owners and modes they were given (%r)" % sorted(fl.items()))
    o = sh("hamsh -c 'echo none > /dev/user ; cat /n/flash/of ; cat /n/flash/open/nf ; echo st-$status'")
    check(DENIED in "\n".join(o) and "fromnone" in o and "private" not in o, "... and they are enforced: none reads its own file, not the owner's private one (%r)" % o)
    stop(r)

    print("[users] --- run 3: a chip from before files had owners (built on the PC by tools/norfs.py)", flush=True)
    import norfs
    seed = tempfile.mkdtemp(prefix="seed-", dir=W)
    os.makedirs(os.path.join(seed, "etc", "ssh"))
    open(os.path.join(seed, "etc", "ssh", "host_ed25519"), "w").write("old-seed\n")
    open(os.path.join(seed, "etc", "note"), "w").write("old-note\n")
    chip3 = os.path.join(W, "chip-old.img")
    so = sys.stdout
    sys.stdout = open(os.devnull, "w")
    try:
        brc = norfs.main(["build", seed, chip3, "--size", str(FLASH_SIZE)])
    finally:
        sys.stdout.close()
        sys.stdout = so
    r = rc.Run(None, more=["-device", "loader,file=%s,addr=0x%x" % (chip3, FLASH_BASE)])

    def sh(cmd, timeout=90):                    # noqa: F811
        return out(r.sh(cmd, timeout))
    fl = modes(sh("ls -l /n/flash/etc")) | modes(sh("ls -l /n/flash/etc/ssh")) | modes(sh("ls -l /n/flash"))
    check(brc == 0 and fl.get("note") == ("-rw-------", "hmicro") and fl.get("host_ed25519") == ("-rw-------", "hmicro") and fl.get("etc") == ("drwxr-xr-x", "hmicro"),
          "a chip whose records have no owner or mode: its files are the host owner's and private (rw-------), its directories rwxr-xr-x (%r)" % sorted(fl.items()))
    o = sh("cat /etc/ssh/host_ed25519 /etc/note ; hamsh -c 'echo none > /dev/user ; cat /etc/ssh/host_ed25519 ; cat /etc/note ; echo st-$status'")
    check(o[:2] == ["old-seed", "old-note"] and "\n".join(o).count(DENIED) == 2, "... the owner reads them (through /etc, the flash's), none reads neither (%r)" % o)
    o = sh("chmod 644 /etc/note ; echo c-$status ; ls -l /n/flash/etc ; hamsh -c 'echo none > /dev/user ; cat /etc/note ; cat /etc/ssh/host_ed25519 ; echo st-$status'")
    check("c-0" in o and modes(o).get("note") == ("-rw-r--r--", "hmicro") and "old-note" in o and "\n".join(o).count(DENIED) == 1,
          "... after the owner's chmod 644 none reads that file, and still not the key (%r)" % o)
    stop(r)

    print("[users] %d failed" % fails)
    for p in rc.runs:
        if p.poll() is None:
            p.kill()
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
