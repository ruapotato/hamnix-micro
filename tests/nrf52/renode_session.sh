#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Feather nRF52840 image, unchanged (build/feather-nrf52840/hmicro.elf),
# in Renode's nRF52840 machine (tests/nrf52/feather_nrf52840.repl: Renode's
# own models of the Cortex-M4F with its NVIC and MPU, UARTE0, RTC1, CLOCK,
# GPIO, 1 MB flash and 256 KB RAM), started the way Adafruit's bootloader
# starts it: MSP and PC from the vector table at 0x26000.  The console is
# Renode's server socket terminal on UARTE0; tests/nrf52/uart_session.py
# types session.txt at it.  Then the transcript is checked.
# What this does NOT cover: the bootloader itself, real clock and UART
# timing, the crystal oscillators (Renode's CLOCK model reports them
# started), electrical levels, flash wait states.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E=build/feather-nrf52840/hmicro.elf
B=build/nrf52/renode; mkdir -p $B
fails=0
ok()  { echo "[renode] ok: $1"; }
bad() { echo "[renode] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
[ -x "$RENODE" ] || { echo "[renode] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
PORT=$(( 20000 + RANDOM % 20000 ))
bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
# Renode's console mode ends when its standard input does: give it one
# that stays open for the length of the session.
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT "${SESSION:-tests/nrf52/session.txt}" $B/console.raw 2> $B/driver.log
drc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
cat $B/driver.log
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console.raw | grep -v '^\[hamsh:stage' > $B/console.txt
S=$B/console.txt
sed 's/^/    /' $S
[ "$drc" = 0 ] && ok "every command was answered" || bad "$drc waits failed (driver.log)"
NPROG=$(ls build/feather-nrf52840/user | grep -cv '\.')
expect "boot banner names the board and the M4F" $S '^Hamnix Micro 0\.[0-9]+ \(milestone [0-9]+\) -- ARM Cortex-M4F, Adafruit Feather nRF52840 Express'
expect "the clocks report" $S '^clocks: HFCLK from the 32 MHz crystal, LFCLK from the RC oscillator$'
expect "/bin runs in place from its flash window" $S '^/bin in place at 0x00060000\.\.'
expect "hamsh runs as a process (its banner)" $S "^hamsh . Hamnix shell"
expect "a built-in" $S '^hello from hamsh$'
expect "threads in a process: thrtest passes all its checks" $S '^thr: all checks passed$'
expect "9P: p9test 1 2 passes (a late answer holds up nobody, Tflush, two reads waiting beside a third request, two servers)" $S '^p9: all checks passed$'
expect "ls /bin" $S '^hamsh$'
expect "ls | wc counts the $NPROG programs" $S "^$NPROG $NPROG [0-9]+\$"
expect "ls | grep" $S '^halt$'
expect "a four-stage pipeline (four children beside the shell)" $S '^2 2 [0-9]+$'
n5="$(grep -cE "^$NPROG $NPROG [0-9]+\$" $S)"
[ "$n5" -ge 2 ] && ok "a pipeline of five programs beside the shell (ls | cat | cat | cat | wc)" || bad "the five-program pipeline did not count the programs ($n5)"
[ "$n5" -ge 3 ] && ok "... and of six (milestone 6: no kernel heap for the sixth one's kernel stack; see renode_mem.sh for what happens when memory does run out)" || bad "the six-program pipeline did not count the programs ($n5)"
expect "a built-in as the first stage of a pipeline" $S '^1 4 22$'
expect "> and >> to a file, read back" $S '^second line$'
expect "< from a file" $S '^2 4 23$'
expect "cp, mkdir, ls /tmp" $S '^copy$'
expect "head" $S '^first line$'
expect "arguments and exit status of a program" $S '^status was 3$'
expect "a binary file (an RWPI ELF) through a pipe" $S "^[0-9]+ [0-9]+ $(stat -c %s build/feather-nrf52840/user/hello)\$"
expect "a program not in /bin: its code copied into RAM, not run in place" $S '^copied program status 3$'
expect "PATH: /bin, then the card's and the flash's /bin" $S '^path is /bin:/sd/bin:/n/flash/bin$'
expect "a file that is not a program is refused with the reason, status 126" $S '^/tmp/copy: exec: not a program \(too short\)$'
expect "... status 126" $S '^not-a-program status 126$'
expect "unknown command" $S '^hamsh: command not found: no-such-command$'
expect "the MPU stops a process reading kernel RAM; the shell carries on" $S '^after the fault 139$'
expect "... reported as an access violation" $S "process [0-9]+ 'ptest' ended: unprivileged access violation at 0x20000000"
expect "/dev/kmesg (1 KB here): the boot banner is still in the kernel's message ring" $S '^HAMNIX MICRO 0\.[0-9]+ \(MILESTONE'
expect "/dev/kmesg: ... and the fault's report" $S "^\*\*\* HAMNIX MICRO: PROCESS [0-9]+ 'PTEST' ENDED: UNPRIVILEGED ACCESS VIOLATION AT 0X20000000"
expect "trace: a program's system calls from its first, through /proc/N/syscall (an RWPI program run in place)" $S '^[0-9]+ write\(1, "traced", 6\) = 6$'
expect "trace: ... and its exit status" $S '^[0-9]+ exits 2$'
expect "/proc/self/mem: a global of the program's data block read back" $S '^mem: own global read back$'
expect "/proc/self/mem: kernel RAM gives nothing" $S '^mem: kernel RAM refused$'
expect "Ctrl-C ends a looping program (UARTE receive interrupt)" $S '^interrupted 130$'
expect "no /sd on this board" $S 'ls: .*/sd'
expect "script by source: started" $S '^script started$'
expect "script: for loop" $S '^script word beta$'
expect "script: arithmetic and if" $S '^script n is 42$'
expect "script: built-in into a pipe" $S '^1 2 13$'
# float64 in the shell: here compiler-rt's soft double precision; the
# expected strings are what the same shell prints on QEMU's Cortex-M7
# (hardware double precision), and what the arithmetic says.
expect "soft double: 7.5 / 2.5 + 0.25" $S '^f1 3\.25$'
expect "soft double: 1.0 / 3.0 (rounding of the last digits)" $S '^f2 0\.333333333333$'
expect "soft double: 2.5 * 4.0 - 0.1" $S '^f3 9\.9$'
expect "soft double: 10.0 / 4 (int to double)" $S '^f5 2\.5$'
expect "a second shell fits beside the first, runs the script and ends with the script's exit status" $S '^second shell status 5$'
[ "$(grep -c '^script n is 42$' $S)" = 2 ] && ok "... the script ran twice: by source, and in the second shell" || bad "the script's output appears $(grep -c '^script n is 42$' $S) times, not 2"
n12="$(grep -cE '^1 2 [78]$' $S)"
[ "$n12" = 12 ] && ok "a loop of 12 pipelines, 24 processes one after another" || bad "the loop of 12 pipelines printed $n12 counts"
expect "ps: Hamnix's, reading /proc/tasks" $S '^ +[0-9]+ +[0-9]+ run +4 proc +[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+ ps$'
expect "free and df" $S '^Mem: +[0-9]+ +[0-9]+$'
expect "setdate and date" $S '^2026-11-27 12:00:0[0-9] UTC$'
expect "uptime, the clock not set: up, processes, idle share" $S '^up [0-9]+ (sec|min), [0-9]+ processes, idle [0-9]+\.[0-9]%$'
expect "uptime with the clock set" $S '^12:0[0-9]:[0-9][0-9] UTC up [0-9]+ (sec|min), [0-9]+ processes, idle [0-9]+\.[0-9]%$'
expect "uname -a" $S '^Hamnix Micro 0\.[0-9]+ Adafruit Feather nRF52840 Express'
expect "which: a program and a built-in" $S '^/bin/uptime$'
expect "... and a built-in" $S '^which: shell built-in$'
expect "cmp: the same files" $S '^cmp-same 0$'
expect "cmp: one file longer" $S '^cmp: EOF on /tmp/c1 after byte 1092$'
expect "printf (a built-in)" $S '^feather\|0042\|ff$'
expect "basename (a built-in)" $S '^name$'
expect "dirname (a built-in)" $S '^/n/flash/dir$'
expect "a background job" $S '^\[1\]\+ Running ptest loop$'
expect "> file 2>&1" $S '^err two$'
expect "seq, sort -r | head" $S '^5$'
expect "tr" $S '^SHOUT$'
expect "mv" $S '^moved-n$'
expect "Ctrl-C ends a pipeline (cat | wc: both wait, the shell names no group for them)" $S '^pipeline interrupted 130$'
expect "kill PID ends the background job" $S '^\[1\]\+ Done ptest loop$'
# milestone 5: namespaces
[ "$(grep -c '^7 21 106$' $S)" = 1 ] && ok "ns: the boot namespace has seven binds (no /sd; /net since the USB functions)" || bad "ns: '7 21 106' seen $(grep -c '^7 21 106$' $S) times, expected 1"
expect "ns: a bind made inside \`ns { }\` (rfork RFNAMEG, a nested vfork) works there" $S '^8 24 131$'
expect "ns: ... and is invisible to the shell" $S '^cat: cannot open /tmp/un/afile: .*file does not exist'
expect "union: merged listing of two directories" $S '^3 3 19$'
expect "union: lookup order" $S '^from-a$'
expect "union: a name only the second directory has" $S '^only-b$'
expect "ns: /proc/self/ns" $S "^bind -a '#t/tmp/ub' /tmp/un\$"
expect "ns: unmount" $S '^cat: cannot open /tmp/un/shared: .*file does not exist'
expect "ns: bind -b over /bin replaces a program inside the block" $S '^  arg: 7$'
expect "ns: ... and only there" $S '^7$'
expect "ns: a clean namespace entered from a template (root = /tmp/ua, /bin, /fd)" $S '^4 4 20$'
expect "devices: ls /dev shows the driver directories" $S '^gpio$'
expect "devices: cat /dev/gpio/red reads the level the red LED's pin is driven to (it is blinking)" $S '^[LH]$'
seq_is() { [ "$(grep -A"$2" -m1 "^$1\$" $S | tr '\n' ' ')" = "$3" ] && ok "$4" || bad "$4 (got '$(grep -A"$2" -m1 "^$1\$" $S | tr '\n' ' ')')"; }
seq_is blue-on 2 "blue-on 1 1 " "devices: echo 1 > /dev/gpio/blue switches the blue LED's pin (P1.10) on: /dev/gpio/blue and /dev/gpio/42 read 1 (Renode's GPIO model)"
seq_is blue-off 1 "blue-off 0 " "devices: ... and echo 0 switches it off"
seq_is red-stays-on 2 "red-stays-on 1 1 " "devices: a write to /dev/gpio/red takes the red LED from the heartbeat: still 1 two seconds later"
seq_is red-off 1 "red-off 0 " "devices: ... and /dev/gpio/47 is the same pin"
seq_is pin26-out 1 "pin26-out 1 " "devices: a header pin (/dev/gpio/26, D9) driven high reads 1"
expect "devices: the button's file cannot be written" $S 'echo: .*|redirect|error'
expect "devices: ls /dev/gpio: red, blue, button and 21 numbered pins" $S '^24 24 [0-9]+$'
expect "help: /bin/help names the namespace commands, 9P and the device files" $S '^  namespace +bind .* unmount NAME'
seq_is p9-list 2 "p9-list a exported-one " "9p: exportfs -s ex /tmp/ex posted in /srv and mounted with the shell's mount: listing and a file through the kernel's client"
seq_is p9-new 1 "p9-new 6 6 28 " "9p: a file created through the mount, appended to with a program's >> (in the server's directory: 6 lines)"
expect "9p: a program copied to the mount runs from it (loaded into RAM: it is not in the flash window)" $S '^  arg: ran-from-9p$'
expect "9p: /proc/self/ns shows the mount" $S '^mount /srv/ex /n/ex$'
seq_is p9-inner 1 "p9-inner exported-one " "9p: a mount made inside ns { } works there"
expect "9p: ... and is not in the shell's namespace" $S '^cat: cannot open /n/inner/a: .*file does not exist'
expect "9p: exportfs as a process: its block in the program arena (the MEM-KB column of ps)" $S '^ +[0-9]+ +[0-9]+ wait +[0-9]+ proc +[0-9]+ .* exportfs$'
expect "9p: unmount" $S '^cat: cannot open /n/ex/a: .*file does not exist'
seq_is p9-jobs 1 "p9-jobs p9-jobs-end " "9p: exportfs ends when its mount and its /srv name are gone"
nn="$(grep -c '^note ok: ' $S)"
[ "$nn" = 18 ] && grep -q '^notes: all passed$' $S && ok "notes: notetest: all $nn checks (handlers in a computing and in a sleeping process, the default action, kill, noted(1), three in a row, ctl stop/start/kill; milestone 8: a process blocked in a pipe read, in waitpid, in a 9P request, in a console read; a note during a handler; d8-d15 across a handler; no room on the stack)" || bad "notes: $nn of 18 checks of notetest passed"
expect "notes: ... the console case ran by itself and passed" $S '^cons-status 0$'
expect "notes: Ctrl-C reaches a foreground program's handler as the note \"interrupt\" (UARTE receive interrupt)" $S "^notetest: note 'interrupt'\$"
expect "notes: ... and the program goes on and ends by itself (42, not 130)" $S '^caught-status 42$'
expect "notes: echo TEXT > /proc/PID/note from the shell reaches the handler" $S "^notetest: note 'from-the-shell'\$"
nd="$(grep -cE '^\[[0-9]+\][+-]? +Done notetest catch$' $S)"
[ "$nd" = 2 ] && ok "notes: the job with the handler ends by itself after its note; echo kill > /proc/PID/note ends a stopped one that has a handler (2 jobs done)" || bad "notes: $nd of 2 'notetest catch' jobs reported done"
expect "ctl: echo stop > /proc/PID/ctl: ps shows the process stopped" $S '^ +[0-9]+ +[0-9]+ stop +[0-9]+ proc .* notetest$'
expect "svc: svc start NAME: the kernel's copy of the supervisor's record in /proc/svc/NAME" $S '^tick  state=running  ns=init  pid=[0-9]+  restart=on-failure  restarts=0  uptime=[0-9]+s  exec=/bin/sleep 100$'
seq_is svc-stopped 1 "svc-stopped tick  state=stopped  ns=init  pid=0  restart=never  restarts=0  exec=/bin/sleep 100 " "svc: echo \"stop tick\" > /proc/svc/ctl: the supervisor takes the request from its mailbox and stops the service"
expect "devices: the I2C bus has no device (and no controller driver) here: nack" $S '^nack$'
expect "devices: /dev/power/ctl" $S '^tickless: +1$'
expect "power: the boot report's power line (REG1, where HFCLK comes from)" $S '^power: REG1 (LDO|DC/DC), HFCLK from '
expect "power: /dev/power/ctl shows the load and the time at 64 MHz" $S '^cpu_ms_64MHz: +[0-9]+$'
expect "power: the UARTE0 console is the enabled peripheral (ENABLE = 8)" $S '^en_uarte0: +8$'
expect "power: USB has a supply here, so the crystal is held (hfxo auto)" $S '^usb_state: +[1-9]'
expect "power: hfxo on is taken" $S '^hfxo_mode: +on$'
expect "power: a chip current estimate, labelled" $S '^est_note: +ESTIMATE from the nRF52840 PS, not measured'
expect "power: cpu 64 pins the only level" $S '^pw-cpu64-0$'
expect "power: cpu 600 refused (the nRF52840 runs at 64 MHz only)" $S '^pw-cpu600-1$'
expect "vi: scripted keystrokes, left with :wq" $S '^vi-status 0$'
expect "vi: the file it wrote is 4 lines, 36 bytes" $S '^4 7 36$'
expect "vi: insert with a correction, dd, O, G \$ x x, o" $S '^appended via o$'
wk="$(sed -n 's/^  processor wake-ups from sleep: *\([0-9]*\)\.[0-9]* per second.*/\1/p' $S | tr '\n' ' ')"
set -- $wk
if [ $# = 2 ]; then
    echo "[renode]   idle at the shell: $1 processor wake-ups per second with tickless idle (RTC1 compare), $2 with the periodic tick"
    [ "$1" -le 20 ] && ok "idle with tickless idle: $1 processor wake-ups per second (20 or fewer)" || bad "$1 wake-ups per second with tickless idle"
    [ "$2" -ge 900 ] && ok "the same with the periodic tick: $2 per second" || bad "$2 wake-ups per second with the periodic tick, expected about 1000"
else
    bad "idlestat printed '$wk'"
fi
expect "suspend, ended by a byte at the console" $S '^woke: console after [0-9]+ ms, processor woken [0-9]+ times in all suspends$'
expect "suspend 2 -n (UARTE receiver off, crystal released), ended by RTC1 after 2000 ms" $S '^woke: timer after 2000 ms, processor woken [0-9]+ times in all suspends$'
expect "a pasted block of 40 command lines (1.4 KB in one write): every line ran, in order" $S '^40 120 600$'
[ "$(grep -c '^hist-03$' $S)" = 2 ] && [ "$(grep -c '^hist-02$' $S)" = 1 ] && [ "$(grep -c '^hist-12$' $S)" = 1 ] \
    && ok "history: twelve commands typed, ten Up keys recall the tenth-previous (echo hist-03), Enter runs it again" \
    || bad "history: ten Up keys did not recall the tenth-previous command (hist-03 printed $(grep -c '^hist-03$' $S) times)"
expect "... with the sender held off while the shell worked, and nothing dropped" $S '^console: [0-9]+ bytes in, input ring peak [0-9]+, sender held off [1-9][0-9]* times, dropped 0, UART overruns 0, other UART errors 0, bytes lost in the DMA buffers 0, counter resyncs 0, unsettled 0, DMA guard intact$'
grep '^console:' $S | sed 's/^/[renode]   /'
expect "'halt 0' ends the run with status 0" $S '^\[hmicro\] exit status 0$'
expect "memory report" $S '^memory: kernel heap peak [0-9]+ of [0-9]+, program arena peak [0-9]+$'
grep '^memory:' $S | sed 's/^/[renode]   /'
expect "/proc/stacks: the handler stack's and the kernel stacks' high-water marks" $S '^handler stack: [0-9]+ of [0-9]+ bytes used by handlers, [0-9]+ by the boot code before them$'
grep '^handler stack\|^kernel stack of a process' $S | sed 's/^/[renode]   /'
grep -c 'fault\|FAULT' $S >/dev/null
echo "[renode] $fails failures"
exit $fails
