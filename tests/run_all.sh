#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Hamnix Micro test runner (called by `make test` after the images are built).
#   1. compiler-side checks from the Adder tree (IR / disassembly, no emulator)
#   2. the Hamnix copies and the third-party C code are unmodified; C and
#      Adder only meet through extern "C" (tests/check_c_link.sh)
#   3. static checks on the linked images
#   4. run-time self-test (milestone 1: arithmetic, FPU, start-up) under QEMU
#   5. kernel tests under QEMU, with console input injected into the UART
#   6. an interactive monitor session, scripted
#   7. the fatal-fault report (deliberate undefined instruction before the
#      scheduler runs)
#   8. the shell session (programs, pipelines, namespaces, device files, 9P
#      mounts)
#   9. 9P from the host: tests/9p/host_test.py against `exportfs /dev/console`;
#      the console line shared by a terminal and 9P both ways
#      (tests/9p/mux_test.py, tools/hmterm.py); network mounts and cpu over TCP
#      (tests/9p/net9p_test.py)
#  10. out of memory: / filled until refusal, a burst of background jobs
#  11. flash: the file system's own tests over a chip model (power cuts),
#      hmfs's over the chip model and a card model (power cuts),
#      then the system across emulator restarts with the chip's content kept
#  13. the hamsh language engine (lib/py) on the PC: the compatibility corpus;
#      lib/utf8.ad on the PC against Python's codecs (tests/utf8)
#  14. Hamnix Micro on the PC: tools/hamnix started as a user starts it
#  15. adderc, the compiler on the device: programs compiled at the shell run
#      and match the normal toolchain's (tests/adderc/run.sh)
#  16. the phone (docs/phone.md): phoned's AT state machine and SMS codec on
#      the PC against the emulated modem (scenarios, fuzz), then phoned in
#      the system with the modem on a UART
#  17. wasm, the WebAssembly runner (tests/wasm/wasm_test.py)
#  18. PLC: inputs latched per cycle (tests/plc/plc_test.py: latch_test.c on
#      plcrt, and the RuSTy demo on the emulated pins when plc-cc is built)
# Exit status is non-zero if anything fails.  Every check is counted: a check
# that does not run makes the count wrong, which is a failure.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ADDER="${ADDER:-../adder}"
QEMU="${QEMU:-qemu-system-arm}"
NM="${NM:-llvm-nm}"
OBJDUMP="${OBJDUMP:-llvm-objdump}"
SIZE="${SIZE:-llvm-size}"
OBJCOPY="${OBJCOPY:-llvm-objcopy}"
# The same runner serves the other QEMU boards (tests/m4/run_all.sh and
# tests/m33/run_all.sh set these): the build directory, the machine, the
# first two hex digits of the 16 MB RAM (where the arenas are) and of the
# kernel's own data, where the card image is loaded, and which sections to
# run.
B="${HMICRO_B:-build}"
MACHINE="${HMICRO_MACHINE:-mps2-an500}"
XP="${HMICRO_XP:-60}"
KP="${HMICRO_KP:-20}"
SDADDR="${HMICRO_SD:-0x20200000}"
ONLY="${HMICRO_ONLY:-1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16}"
want() { case " $ONLY " in *" $1 "*) return 0;; esac; return 1; }
# An image ends its run by printing "[hmicro] exit status N" and requesting a
# system reset; -no-reboot turns the reset into the end of the emulator run.
# No semihosting: the guest has no channel to the host except its UART.
QFLAGS="-M $MACHINE -nographic -monitor none -serial stdio -no-reboot"
# Kernel tests run with QEMU's instruction counter as the clock (32 ns per
# instruction, idle time skipped): tick-exact timing checks then do not depend
# on how busy the host is.  The monitor session below runs in real time.
ICOUNT="-icount shift=5,sleep=off"
# The "card": a FAT32 image placed in the RAM disk before the kernel starts
# (the Makefile builds it with mtools).
SDCARD="-device loader,file=$B/sd.img,addr=$SDADDR"
fails=0
ok()  { echo "[test] ok: $1"; }
bad() { echo "[test] FAIL: $1"; fails=$((fails+1)); }
expect() {  # expect <description> <file> <extended regex>
    if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/ in $2)"; fi
}

# Status of a finished run: 124 if QEMU had to be killed, otherwise the N of
# the image's last "[hmicro] exit status N" line, 125 if it printed none.
run_status() {  # run_status <logfile> <exit status of timeout/qemu>
    [ "$2" -eq 124 ] && return 124
    local n; n="$(tr -d '\r' < "$1" | sed -n 's/^\[hmicro\] exit status \([0-9]*\)$/\1/p' | tail -1)"
    [ -n "$n" ] || return 125
    return "$n"
}
run_qemu() {  # run_qemu <elf> <logfile>  -> status of the run (see run_status)
    setpriv --pdeathsig TERM timeout 60 "$QEMU" $QFLAGS -kernel "$1" </dev/null >"$2" 2>"$2.err"
    run_status "$2" $?
}

# Start QEMU with its serial input on a FIFO we can write to while watching
# its output.  qemu_start <elf> <logfile> [extra qemu flags]; then say/wait_for;
# qemu_wait returns the exit status.
qemu_start() {
    rm -f $B/uart.in; mkfifo $B/uart.in
    : > "$2"
    setpriv --pdeathsig TERM timeout 300 "$QEMU" $QFLAGS ${3:-} -kernel "$1" <$B/uart.in >"$2" 2>"$2.err" &
    QPID=$!
    exec 9>$B/uart.in
    QLOG="$2"
}
wait_for() {  # wait_for <fixed string> [occurrences]  (up to 60 s)
    local n="${2:-1}" i=0
    while [ "$(grep -cF -- "$1" "$QLOG" 2>/dev/null)" -lt "$n" ]; do
        i=$((i+1)); [ $i -gt 600 ] && return 1
        kill -0 $QPID 2>/dev/null || return 1
        sleep 0.1
    done
}
say() { printf "$1" >&9; }
qemu_wait() { local rc; wait $QPID; rc=$?; exec 9>&-; rm -f $B/uart.in; run_status "$QLOG" $rc; }

if want 1; then
echo "[test] === 1. compiler: thumbv7em target ($ADDER/scripts/test_llvm_thumbv7em.sh)"
if bash "$ADDER/scripts/test_llvm_thumbv7em.sh" > $B/compiler_test.log 2>&1; then
    ok "compiler regression test ($(grep -c '   ok:' $B/compiler_test.log) assertions)"
else
    bad "compiler regression test (see $B/compiler_test.log)"; grep -v '   ok:' $B/compiler_test.log
fi

fi
if want 2; then
echo "[test] === 2. files that came from Hamnix are recorded (docs/PROVENANCE.md); every board defines the same sizes"
nfrom=0
while IFS='|' read -r _ path _; do
    path="$(echo "$path" | tr -d ' `')"
    case "$path" in */*.ad) ;; *) continue;; esac
    nfrom=$((nfrom+1))
    [ -f "$path" ] || { bad "docs/PROVENANCE.md lists $path, which does not exist"; continue; }
    head -1 "$path" | grep -q '^# Hamnix Micro: copied from Hamnix .* at commit [0-9a-f]\{40\}' || bad "$path does not name its origin in its first line"
done < docs/PROVENANCE.md
[ "$nfrom" -ge 30 ] && ok "$nfrom files from Hamnix listed, each present and naming its origin" || bad "$nfrom files listed in docs/PROVENANCE.md, expected at least 30"
# Every emulator a test starts dies with the test (tests/leash_test.py):
# `setpriv --pdeathsig TERM` at every place that starts one, and a killed
# driver, Python and bash, takes its QEMU with it
python3 -I tests/leash_test.py $B > $B/leash_test.log 2>&1 \
    && ok "tests: every emulator is leashed to its driver: $(grep -c '^\[leash\] ok: ' $B/leash_test.log) checks (tests/leash_test.py)" \
    || { bad "tests: emulators not leashed to their drivers ($B/leash_test.log)"; grep FAIL $B/leash_test.log; }
# The shell's line buffers are taken on demand: every use must come after
# a request for the buffer, on every path (tests/shell/check_linebuf.py).
# The modules written in Python (lib/py/frozen/*.py) are in the image as
# lib/py/frozen.ad, which scripts/pyfrozen.py makes from them.
python3 -I scripts/pyfrozen.py lib/py/frozen $B/frozen.ad && cmp -s $B/frozen.ad lib/py/frozen.ad \
    && ok "hamsh: lib/py/frozen.ad is what scripts/pyfrozen.py makes of lib/py/frozen/*.py ($(ls lib/py/frozen/*.py | wc -l) modules)" \
    || bad "hamsh: lib/py/frozen.ad differs from scripts/pyfrozen.py's output (run: python3 scripts/pyfrozen.py lib/py/frozen lib/py/frozen.ad)"
python3 -I tests/shell/check_linebuf.py user/hamnix/hamsh.ad > $B/check_linebuf.log 2>&1 \
    && ok "hamsh: $(tail -1 $B/check_linebuf.log | sed 's/^check_linebuf: //')" \
    || bad "hamsh: a line buffer is used without a request before it ($B/check_linebuf.log)"
nheads="$(grep -l '^# Hamnix Micro: copied from Hamnix' $(git ls-files '*.ad' 2>/dev/null || find . -name '*.ad' -not -path './build/*') 2>/dev/null | wc -l)"
[ "$nheads" = "$nfrom" ] && ok "no file names a Hamnix origin without being listed" || bad "$nheads files name a Hamnix origin, $nfrom are listed"
npatch="$(find . -name '*.patch' -not -path './build/*' -not -path './third_party/*' | wc -l)"
[ "$npatch" = 0 ] && ok "no patch files: sources are edited in place" || bad "$npatch .patch files in the tree"
# The sizes a board chooses: the same names, each once, in every board's file.
for cf in config progs shell; do
    ref="$(grep -o '^[A-Za-z_][A-Za-z0-9_]*:' boards/mps2_an500/$cf.ad | sort)"
    nn="$(echo "$ref" | wc -l)"; same=1
    [ "$(echo "$ref" | uniq -d | wc -l)" = 0 ] || { bad "boards/mps2_an500/$cf.ad defines a name twice"; same=0; }
    for bd in boards/*/; do
        [ -f "$bd$cf.ad" ] || { bad "$bd has no $cf.ad"; same=0; continue; }
        [ "$(grep -o '^[A-Za-z_][A-Za-z0-9_]*:' "$bd$cf.ad" | sort)" = "$ref" ] || { bad "$bd$cf.ad does not define the same names as boards/mps2_an500/$cf.ad"; same=0; }
    done
    [ $same = 1 ] && ok "every board's $cf.ad defines the same $nn sizes"
done

# TweetNaCl, which lib/crypto/c25519.ad ports, kept as it came (docs/PROVENANCE.md)
ntn=0
while read -r sum name; do
    have="$(sha256sum < "third_party/tweetnacl/$name" | cut -d' ' -f1)"
    [ "$have" = "$sum" ] && ntn=$((ntn+1)) || bad "third_party/tweetnacl/$name differs from the recorded upstream file"
done < <(sed -n '/^Files taken/,/^$/p' third_party/tweetnacl/UPSTREAM | grep -E '^[0-9a-f]{64}  ')
[ "$ntn" = 2 ] && ok "third_party/tweetnacl: both files as recorded in its UPSTREAM"
# wasm3, the interpreter of the wasm runner, kept as it came; and nothing in
# its directory that UPSTREAM does not list
nw3=0
while read -r sum name; do
    have="$(sha256sum < "third_party/wasm3/$name" | cut -d' ' -f1)"
    [ "$have" = "$sum" ] && nw3=$((nw3+1)) || bad "third_party/wasm3/$name differs from the recorded upstream file"
done < <(sed -n '/^Files taken/,/^$/p' third_party/wasm3/UPSTREAM | grep -E '^[0-9a-f]{64}  ')
nw3f="$(find third_party/wasm3 -type f ! -name UPSTREAM | wc -l)"
[ "$nw3" = "$nw3f" ] && ok "third_party/wasm3: its $nw3 files as recorded in its UPSTREAM" || bad "third_party/wasm3: $nw3 files match UPSTREAM, $nw3f are there"
# The crypto's known-answer tests on this PC (lib/crypto compiled by the
# Adder LLVM lane for x86-64; the device runs them as `ssh -T`, qemu-m4 as
# `cryptotest` in section 8)
if B=$B/crypto-host ADDER=$ADDER bash tests/crypto/host.sh > $B/crypto-host.log 2>&1; then
    ok "crypto: $(grep -c '^kat: ok' $B/crypto-host.log) known-answer checks (SHA-2, X25519, Ed25519, ChaCha20, Poly1305, the OpenSSH packet, hamnix-9ps v1's exchange hash, keys and record; for TLS: AES-GCM, ChaCha20-Poly1305, SHA-384, HKDF, ECDSA, RSA, RFC 8448's handshake) on the PC"
else
    bad "crypto: known-answer tests on the PC ($B/crypto-host.log)"; grep -v '^kat: ok' $B/crypto-host.log | tail -5
fi
# Time zones and the calendar (lib/tz.ad, which the kernel and date and ls
# compile) on this PC, against the C library's answers for the same POSIX
# TZ strings (tests/time/tz_host.sh)
if B=$B/tz-host ADDER=$ADDER bash tests/time/tz_host.sh > $B/tz-host.log 2>&1; then
    ok "time zones: $(sed -n 's/^\[tz\] ok: //p' $B/tz-host.log)"
else
    bad "time zones: lib/tz.ad against the C library on the PC ($B/tz-host.log)"; tail -5 $B/tz-host.log
fi

echo "[test] === 2b. third-party C code is unmodified, and C and Adder only meet through extern \"C\""
nthird=0
while read -r sum name; do
    [ ${#sum} = 64 ] || continue
    nthird=$((nthird+1))
    have="$(sha256sum < "third_party/sensirion-sht4x/$name" | cut -d' ' -f1)"
    [ "$have" = "$sum" ] || bad "third_party/sensirion-sht4x/$name differs from the recorded upstream file"
done < third_party/sensirion-sht4x/UPSTREAM
[ "$nthird" = 9 ] && ok "9 Sensirion files match the hashes in UPSTREAM" || bad "$nthird Sensirion files listed in UPSTREAM, expected 9"
# compiler-rt's builtins (the Cortex-M4F's software float64: make test-m4),
# byte for byte (until 2026-12-05 the Feather's tests checked these)
ncrt=0; crtbad=0
while read -r sum name; do
    ncrt=$((ncrt+1))
    [ "$(sha256sum < "third_party/llvm-compiler-rt-builtins/$name" | cut -d' ' -f1)" = "$sum" ] || { bad "third_party/llvm-compiler-rt-builtins/$name differs from UPSTREAM"; crtbad=1; }
done < <(grep -E '^[0-9a-f]{64}  ' third_party/llvm-compiler-rt-builtins/UPSTREAM)
[ $ncrt -gt 3 ] && [ $crtbad = 0 ] && ok "$ncrt compiler-rt builtins files match the hashes in UPSTREAM" || [ $crtbad = 1 ] || bad "compiler-rt: $ncrt hashes in UPSTREAM"
KO="$B/startup.o $B/aeabi.o $B/cpu.o $B/switch.o $B/fptest.o"
if bash tests/check_c_link.sh $B/ktest.ll $B/ktest.o $KO -- $B/c/*.o > $B/clink.log 2>&1; then
    ok "link rule: $(sed 's/^ok: //' $B/clink.log)"
else
    bad "link rule violated"; cat $B/clink.log
fi
# the rule must catch a C object that uses bare libc names or kernel functions
"${CLANG:-clang}" --target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -ffreestanding -fno-builtin -O1 \
    -c tests/c/bad_libc.c -o $B/c_bad.o 2>$B/c_bad.err || bad "cannot compile tests/c/bad_libc.c"
bash tests/check_c_link.sh $B/ktest.ll $B/ktest.o $KO -- $B/c/*.o $B/c_bad.o > $B/clink_bad.log 2>&1; rc=$?
[ $rc -ne 0 ] && ok "link rule rejects a bad C object" || bad "link rule accepted tests/c/bad_libc.c"
expect "  ... C calling the Adder-convention memcpy" $B/clink_bad.log "^R1: C code calls 'memcpy'"
expect "  ... C calling an Adder kernel function" $B/clink_bad.log "^R1: C code calls 'kmalloc'"
expect "  ... C defining a bare C library name" $B/clink_bad.log "^R3: .*'strlen'"

rm -f $B/*.bin
fi
if want 3; then
echo "[test] === 3. static checks on the images"
# every system call's arguments reach the kernel: the table of stack
# arguments (kernel/syscall.ad _stack_args_slow) against what each handler
# uses and what the programs pass (tests/check_syscall_args.py); and the
# check itself fails when an entry is taken out of the table
python3 -I tests/check_syscall_args.py . > $B/syscall_args.log 2>&1; sarc=$?
cat $B/syscall_args.log
[ $sarc -eq 0 ] && ok "system call arguments: $(sed -n 's/^check_syscall_args: \([0-9]* system calls handled.*\)$/\1/p' $B/syscall_args.log)" || bad "system call arguments: the table of stack arguments and the handlers or the programs disagree ($B/syscall_args.log)"
rm -rf $B/sa-neg; mkdir -p $B/sa-neg/kernel && sed '/^    if nr == SYS_SEG:$/{N;/bytes in the registers; reach/d}' kernel/syscall.ad > $B/sa-neg/kernel/syscall.ad
for d in user lib tests demo; do ln -s "$(pwd)/$d" $B/sa-neg/$d; done
python3 -I tests/check_syscall_args.py $B/sa-neg > $B/syscall_args_neg.log 2>&1; snrc=$?
[ $snrc -eq 1 ] && grep -q 'FAIL SYS_SEG (530): the handler uses 1 argument(s) after the first, the table fetches 0' $B/syscall_args_neg.log && ok "system call arguments: with seg's entry taken out of the table the check fails and names it (the fault of 2026-12-14)" || bad "system call arguments: the check did not fail on a table without seg's entry ($B/syscall_args_neg.log)"
for img in hmicro monitor ktest selftest; do
    undef="$("$NM" -u $B/$img.elf | wc -l)"
    [ "$undef" = 0 ] && ok "$img: no undefined symbols" || bad "$img: $undef undefined symbols"
done
sym() { "$NM" $B/$1.elf | awk -v s="$2" '$3==s{print $1}'; }
word() {  # word <img> <address>: little-endian word of the flash image at that address
    [ -f $B/$1.bin ] || "$OBJCOPY" -O binary -j .boot -j .text $B/$1.elf $B/$1.bin
    od -An -tx4 -j $(($2)) -N 4 $B/$1.bin | tr -d ' '
}
[ "$(sym hmicro hmicro_boot_vectors)" = "00000000" ] && ok "boot vectors at 0x00000000" || bad "boot vectors at $(sym hmicro hmicro_boot_vectors)"
[ "$(sym hmicro hmicro_vectors)" = "00001000" ] && ok "vector table at 0x00001000, behind the null guard" || bad "vector table at $(sym hmicro hmicro_vectors)"
[ "$(word hmicro 0)" = "$(sym hmicro __stack_top)" ] && ok "word 0 is the initial stack pointer (0x$(word hmicro 0))" || bad "word 0 is $(word hmicro 0)"
[ "$((0x$(word hmicro 4)))" = "$((0x$(sym hmicro Reset_Handler) + 1))" ] && ok "word 4 is Reset_Handler with the Thumb bit" || bad "word 4 is $(word hmicro 4)"
[ "$(word hmicro 0x20)" = "00000000" ] && [ "$(word hmicro 0xffc)" = "00000000" ] && ok "nothing else lives in the first 4 KB" || bad "the null-guard area is not empty"
for v in "11:svc_handler" "14:pendsv_handler" "15:systick_handler" "16:uart0_rx_handler"; do
    n="${v%%:*}"; s="${v#*:}"
    [ "$((0x$(word hmicro $((0x1000 + n*4)))))" = "$((0x$(sym hmicro $s) + 1))" ] && ok "vector $n is $s" || bad "vector $n is $(word hmicro $((0x1000 + n*4))), $s is $(sym hmicro $s)"
done
fp="$(grep -cE 'v(mul|div|add|sub)\.f64' $B/selftest.lst)"
[ "$fp" -gt 20 ] && ok "self-test uses double-precision FPU instructions ($fp)" || bad "only $fp f64 FPU instructions"
soft="$(cat $B/hmicro.lst $B/ktest.lst $B/selftest.lst | grep -cE '__aeabi_d(add|sub|mul|div)|__adddf3|__muldf3')"
[ "$soft" = 0 ] && ok "no soft-float arithmetic calls" || bad "$soft soft-float calls"
vol="$(awk '/^define .*@test_volatile_mmio\(/{f=1} f&&/(load|store) volatile i32/{n++} /^}/{f=0} END{print n+0}' $B/selftest.ll)"
[ "$vol" = 7 ] && ok "test_volatile_mmio: 5 volatile loads + 2 volatile stores of CTRL in the IR" || bad "test_volatile_mmio has $vol volatile accesses, want 7"
dsz="$("$SIZE" -A $B/hmicro.elf | awk '$1==".data"{print $2}')"
nstr="$(grep -c '^@\.Lstr.* = internal constant' $B/hmicro.ll)"; nstrw="$(grep -c '^@\.Lstr.* = internal global' $B/hmicro.ll)"
[ "$nstrw" = 0 ] && [ "$nstr" -gt 100 ] && [ "$dsz" -lt 4096 ] && ok "string literals are constants ($nstr of them; .data is $dsz bytes)" || bad "string literals: $nstr constant, $nstrw writable, .data $dsz bytes"
tb="$("$SIZE" -A $B/hmicro.elf | awk '$1==".xbss"{print $3}')"
[ "$((tb))" = "$((0x60000000))" ] && ok "the large file-system table is placed in the 16 MB region" || bad ".xbss at $tb"
nv="$(grep -c '^define void @' $B/hmicro.ll)"
[ "$nv" -gt 50 ] && ok "result-less functions are emitted as void ($nv of them)" || bad "only $nv void functions"

fi
if want 4; then
echo "[test] === 4. run-time self-test under QEMU (milestone 1 checks)"
EXPECTED_SELF="$(grep -cE '^ +check\(' demo/main.ad)"
run_qemu $B/selftest.elf $B/selftest.out; rc=$?
cat $B/selftest.out
[ $rc -eq 0 ] && ok "exit status 0" || bad "exit status $rc (124 = timed out)"
nfail="$(grep -c '^FAIL ' $B/selftest.out)"; npass="$(grep -c '^PASS ' $B/selftest.out)"
[ "$nfail" = 0 ] && ok "no FAIL lines" || bad "$nfail FAIL lines"
[ "$npass" = "$EXPECTED_SELF" ] && ok "$npass PASS lines (all $EXPECTED_SELF checks ran)" || bad "$npass PASS lines, expected $EXPECTED_SELF"
expect "RESULT: PASS" $B/selftest.out '^RESULT: PASS'

fi
if want 5; then
echo "[test] === 5. kernel tests under QEMU (threads, sync, system calls, MPU, heap, files, C code, processes, pipes, console)"
EXPECTED_K="$(grep -cE '^ +check\(' tests/ktest_main.ad)"
rm -rf $B/panel-ktest $B/panel-ktest.bin; mkdir -p $B/panel-ktest
# the second UART is the fake e-paper panel's output (drivers/display/fakepanel.ad)
qemu_start $B/ktest.elf $B/ktest.out "$ICOUNT $SDCARD -serial file:$B/panel-ktest.bin"
if wait_for "-- 9. console"; then
    # typed "by hand": a line, corrections with DEL and backspace, a line
    # killed with Ctrl-U, a line read in two pieces, Ctrl-D
    for keys in 'status report\r' 'backspacx\x7fe wot\x08rks\r' 'first try\x15second try\r' 'long line\r' '\x04'; do
        say "$keys"; sleep 0.2
    done
else
    bad "the kernel tests never reached the console group"
fi
qemu_wait; rc=$?
tr -d '\r' < $B/ktest.out > $B/ktest.txt
cat $B/ktest.txt
[ $rc -eq 0 ] && ok "exit status 0" || bad "exit status $rc (124 = timed out; otherwise the number of failed checks)"
nfail="$(grep -c '^FAIL ' $B/ktest.txt)"; npass="$(grep -c '^PASS ' $B/ktest.txt)"
[ "$nfail" = 0 ] && ok "no FAIL lines" || bad "$nfail FAIL lines"
[ "$npass" = "$EXPECTED_K" ] && ok "$npass PASS lines (all $EXPECTED_K checks ran)" || bad "$npass PASS lines, expected $EXPECTED_K"
expect "RESULT: PASS" $B/ktest.txt '^RESULT: PASS'
# the fault reports must name the thread
expect "stack overflow reported with the thread's name (user)" $B/ktest.txt "thread [0-9]+ 'deep-user' ended: stack overflow at 0x${XP}f"
expect "stack overflow reported with the thread's name (kernel thread)" $B/ktest.txt "thread [0-9]+ 'deep-kern' ended: stack overflow at 0x${XP}[0-3]"
expect "kernel-memory access reported with the thread's name" $B/ktest.txt "thread [0-9]+ 'peek' ended: unprivileged access violation at 0x$KP"
expect "null pointer reported at address 0" $B/ktest.txt "'null-user' ended: unprivileged access violation at 0x00000000"
expect "console echo: the typed line came back" $B/ktest.txt '^status report$'
expect "console echo: Ctrl-U rubbed the line out" $B/ktest.txt 'first try.*second try'
cyc="$(sed -n 's/^BENCH yield ping-pong: \([0-9]*\) context switches in \([0-9]*\) timer cycles.*/\1 \2/p' $B/ktest.txt)"
if [ -n "$cyc" ]; then
    set -- $cyc
    # 40 ns per timer cycle, 32 ns per instruction under -icount shift=5
    echo "[test] info: $(( $2 * 40 / 32 / $1 )) instructions per voluntary context switch ($1 switches, yield call included)"
    ok "context-switch benchmark ran"
else
    bad "no benchmark line"
fi
cyc="$(sed -n 's/^BENCH system call: \([0-9]*\) calls in \([0-9]*\) timer cycles (thread start and exit alone: \([0-9]*\)).*/\1 \2 \3/p' $B/ktest.txt)"
if [ -n "$cyc" ]; then
    set -- $cyc
    echo "[test] info: $(( ($2 - $3) * 40 / 32 / $1 )) instructions per system-call round trip (gettid from an unprivileged thread, $1 calls)"
    ok "system-call benchmark ran"
else
    bad "no system-call benchmark line"
fi

# process figures (instructions = timer cycles * 40 / 32, as above)
bench() { sed -n "s/^BENCH $1: .* in \([0-9]*\) timer cycles.*/\1/p" $B/ktest.txt; }
c_spawn="$(bench spawn)"; c_rfork="$(bench rfork)"; c_pipe="$(bench pipe)"
c_hamsh="$(sed -n 's/^BENCH hamsh: .*collect: \([0-9]*\) timer cycles.*/\1/p' $B/ktest.txt)"
if [ -n "$c_spawn" ] && [ -n "$c_rfork" ] && [ -n "$c_pipe" ] && [ -n "$c_hamsh" ]; then
    i_spawn=$(( c_spawn * 40 / 32 / 20 ))
    echo "[test] info: $i_spawn instructions per spawn + exit + wait of /bin/ptest ($(stat -c %s $B/user/ptest)-byte file)"
    echo "[test] info: $(( (c_rfork * 40 / 32 - i_spawn) / 20 )) instructions per rfork + exec + exit + wait of the same program"
    echo "[test] info: $(( c_hamsh * 40 / 32 )) instructions to start /bin/hamsh ($(stat -c %s $B/user/hamsh)-byte file), run an empty script and collect it"
    echo "[test] info: pipe: $(( (c_pipe * 40 / 32 - 2 * i_spawn) * 100 / 1048576 )) instructions per 100 bytes, process to process (1 MiB in 4 KiB writes and reads)"
    ok "process benchmarks ran"
else
    bad "process benchmark lines missing"
fi
expect "tmpfs per-file cost reported" $B/ktest.txt '^BENCH tmpfs: an empty file takes 0 bytes of kernel heap, its first byte [0-9]+ more'
expect "a faulting process is reported as a process, by name" $B/ktest.txt "process [0-9]+ 'ptest' ended: stack overflow at 0x$XP"
expect "a breakpoint instruction in a process is reported, the system carries on" $B/ktest.txt "process [0-9]+ 'ptest' ended: breakpoint instruction or escalated fault"
if [ -e $B/user/crel ]; then
    expect "the loaded C program printed through its relocated pointers" $B/ktest.txt '^crel: relocated pointers ok$'
else
    ok "no /bin/crel on this board: its programs are RWPI, which cannot have absolute pointers in their data"
fi

# What the fake panel received, as images (tests/display/panel2png.py), and
# the text on the last one read back from its pixels with the font.
FONT=third_party/font8x8/font8x8_basic.h
have="$(sha256sum < $FONT | cut -d' ' -f1)"
[ "$have" = "$(awk '$2=="font8x8_basic.h"{print $1}' third_party/font8x8/UPSTREAM)" ] && ok "third_party/font8x8/font8x8_basic.h matches the hash in UPSTREAM" || bad "third_party/font8x8/font8x8_basic.h differs from the recorded upstream file"
P=$B/panel-ktest.txt
python3 -I tests/display/panel2png.py $B/panel-ktest.bin $B/panel-ktest --font $FONT --yscale 2 --keep 3 > $P 2>&1; prc=$?
tail -36 $P
[ $prc -eq 0 ] && ok "display: the fake panel's stream is well-formed, every record's checksum holds, every PNG reads back as written" || bad "display: panel2png.py failed ($prc)"
nrec="$(sed -n 's/^   fake panel: \([0-9]*\) records.*/\1/p' $B/ktest.txt)"
[ -n "$nrec" ] && [ "$(grep -c '^#[0-9]* [FPS] ' $P)" = "$nrec" ] && ok "display: the host received all $nrec records the kernel says it sent" || bad "display: the kernel sent '$nrec' records, the host found $(grep -c '^#[0-9]* [FPS] ' $P)"
expect "display: the 2-bit frame holds all four grey levels" $P '^#0 F 2 0 0 400 300 sum ok levels 0,1,2,3$'
expect "display: the partial refresh of a 30-pixel change was a 40 x 10 window at x = 8" $P '^#[0-9]+ P 1 8 40 40 10 sum ok$'
expect "display: the panel was put to sleep last" $P '^#[0-9]+ S 1 0 0 0 0 sum ok$'
txt() { awk '/^text:$/{f=1; next} f' $P | sed -n "$1p"; }
[ "$(txt 1)" = "Hamnix Micro display test" ] && [ "$(txt 2)" = "0123456789 ABCDEFGHIJKLMNOPQRSTUVWXYZ" ] \
    && [ "$(txt 3)" = 'abcdefghijklmnopqrstuvwxyz !"#$%&'"'"'()*+,-./:;<=>?@[]^_`{|}~' ] \
    && ok "display: the last frame's pixels read back as the text that was written (95 printable characters)" \
    || bad "display: text read back from the last frame: '$(txt 1)' / '$(txt 2)' / '$(txt 3)'"
[ "$(txt 6)" = "          placed at row 6, column 11" ] && [ "$(txt 8)" = "plain inverse plain" ] && [ "$(txt 30 | sed 's/^ *//')" = "end" ] && [ "$(txt 30 | wc -c)" = 93 ] \
    && ok "display: cursor addressing, an inverse word and the last cell row (row 30, column 90) are where they belong in the image" \
    || bad "display: rows 6, 8, 30 read back as '$(txt 6)' / '$(txt 8)' / '$(txt 30)'"
fi
if want 6; then
echo "[test] === 6. monitor session over the UART (real-time clock, commands typed by the harness)"
qemu_start $B/monitor.elf $B/monitor.out
p=0
cmd() {  # send one command line and wait for the next prompt
    p=$((p+1))
    wait_for "hmicro> " $p || { bad "no prompt #$p from the monitor"; return 1; }
    say "$1\\r"
}
cmd 'help'
cmd 'ps'
cmd 'heap'
cmd 'mkdir /tmp/d'
cmd 'write /tmp/d/hello.txt Hello,  Hamnix Micro!'
cmd 'append /tmp/d/hello.txt second lime\x7f\x7f\x7fine'
cmd 'ls /'
cmd 'ls /tmp/d'
cmd 'cat /tmp/d/hello.txt'
cmd 'stat /tmp/d/hello.txt'
cmd 'cd /tmp/d'
cmd 'pwd'
cmd 'mv hello.txt ../moved.txt'
cmd 'ls /tmp'
cmd 'cat /nope'
cmd 'ls /dev'
cmd 'fault stack'
cmd 'fault kread'
cmd 'fault null'
cmd 'fault udf'
cmd 'rm /tmp/moved.txt'
cmd 'cd /'
cmd 'rm /tmp/d'
cmd 'ls /tmp'
cmd 'ps'
cmd 'heap'
cmd 'info'
cmd 'bogus'
cmd 'halt 0'
qemu_wait; rc=$?
tr -d '\r' < $B/monitor.out > $B/monitor.txt
cat $B/monitor.txt
M=$B/monitor.txt
[ $rc -eq 0 ] && ok "monitor: 'halt 0' ended the run with status 0" || bad "monitor: exit status $rc"
expect "monitor: banner" $M '^Hamnix Micro 0\.2 \(milestone 2\)'
expect "monitor: 29 prompts" $M 'hmicro> halt 0'
expect "monitor: help lists the commands" $M '^  ps +threads: state'
expect "monitor: ps lists the idle thread" $M '^ +1 idle +ready +7 kern +[0-9]+/ +[0-9]+ +- +[0-9]+ +[0-9]+$'
expect "monitor: ps shows itself running with its stack high-water mark" $M '^ +3 monitor +running +2 kern +[0-9]+/ 15360 '
expect "monitor: heap statistics, consistent" $M '^kernel heap: total [0-9]+  used [0-9]+  peak [0-9]+  free [0-9]+ in [0-9]+ block'
expect "monitor: heap consistency check is 0" $M 'requested bytes live [0-9]+  consistency 0$'
expect "monitor: write reports the byte count" $M '^wrote 22 bytes to /tmp/d/hello.txt$'
expect "monitor: ls / shows dev, tmp and etc" $M '^dev$'
expect "monitor: ls shows the new file" $M '^hello.txt$'
expect "monitor: cat prints the first line" $M '^Hello,  Hamnix Micro!$'
expect "monitor: cat prints the appended line, edited with DEL on the way in" $M '^second line$'
expect "monitor: stat" $M '^/tmp/d/hello.txt: file, 34 bytes, mode 1a4, mtime [0-9]+$'
expect "monitor: pwd after cd" $M '^/tmp/d$'
expect "monitor: mv with relative paths" $M '^moved.txt$'
expect "monitor: error with the kernel's error string" $M '^cat: error -2 \(file does not exist\)$'
expect "monitor: /dev lists the console" $M '^console$'
expect "monitor: stack-overflow fault names the thread" $M "thread [0-9]+ 'stack' ended: stack overflow at 0x60"
expect "monitor: the system carries on after it" $M "^thread 'stack' exited with code 139; the system carries on$"
expect "monitor: kernel read fault" $M "'kread' ended: unprivileged access violation at 0x20"
expect "monitor: null pointer fault" $M "'null' ended: unprivileged access violation at 0x00000000"
expect "monitor: undefined instruction" $M "^thread 'udf' exited with code 132"
expect "monitor: counters" $M '^system calls [0-9]+  thread faults 4  console bytes in [0-9]+  open files 1$'
expect "monitor: unknown command" $M '^unknown or incomplete command: bogus'
nd="$(grep -c '^d$' $M)"; [ "$nd" = 1 ] && ok "monitor: /tmp/d listed once, gone after rm" || bad "monitor: /tmp/d listed $nd times"

fi
if want 7; then
echo "[test] === 7. fatal-fault report under QEMU (undefined instruction before the scheduler runs)"
run_qemu $B/faulttest.elf $B/faulttest.out; rc=$?
cat $B/faulttest.out
[ $rc -eq 3 ] && ok "exit status 3 (fault handler ended the run)" || bad "exit status $rc, want 3"
expect "reported as UsageFault" $B/faulttest.out 'Hamnix Micro FAULT: UsageFault \(exception 6\)'
expect "CFSR = 0x00010000 (UFSR.UNDEFINSTR)" $B/faulttest.out 'CFSR  = 0x00010000'
expect "UNDEFINSTR decoded" $B/faulttest.out 'UFSR.UNDEFINSTR'
udf="$(awk '/\tudf\t/{sub(":","",$1); print $1; exit}' $B/faulttest.lst)"
pc="$(tr -d '\r' < $B/faulttest.out | awk '$1=="pc"{print $3}')"
[ -n "$udf" ] && [ "$((pc))" = "$((0x$udf))" ] && ok "stacked pc ($pc) is the address of the udf instruction" \
    || bad "stacked pc '$pc' vs udf at '$udf'"
grep -q 'continued past udf' $B/faulttest.out && bad "execution continued past the fault" || ok "execution did not continue past the fault"

fi
if want 8; then
echo "[test] === 8. the shell: Hamnix's hamsh as a process on the UART console, running programs from /bin"
# The session is typed into the emulated UART like the monitor session above.
# hamsh redraws its prompt line at every keystroke, so prompts cannot be
# counted; instead every command is followed by `wc < /dev/null`, whose output
# "0 0 0" is never part of what was typed, and the harness waits for the n-th
# one before it types the next command.
rm -rf $B/panel-shell $B/panel-shell.bin; mkdir -p $B/panel-shell
# The board's third UART (/dev/eia1) is a Unix socket, and at its other end
# tools/hm9pd.py serves a directory of this machine with 9P: the "PC" that
# the session mounts over a serial line.
PCDIR=$B/9p-pcdir; rm -rf $PCDIR $B/eia1.sock; mkdir -p $PCDIR/sub
echo 'a file on the PC' > $PCDIR/readme; echo 'pc-deep' > $PCDIR/sub/d
qemu_start $B/hmicro.elf $B/shell.out "$SDCARD -serial file:$B/panel-shell.bin -serial unix:$B/eia1.sock,server=on,wait=off"
python3 -I tools/hm9pd.py --unix $B/eia1.sock $PCDIR 2> $B/hm9pd.log &
PCPID=$!
m=0
sh() {  # type one command line, then the marker command; wait for the marker
    m=$((m+1))
    say "$1\\r"; say 'wc < /dev/null\r'
    wait_for "0 0 0" $m || { bad "shell: no answer to command #$m ($1)"; return 1; }
}
shn() { say "$1\\r"; }  # type a command line without the marker (it reads no input, so the next line may be typed ahead)
# (The shell throws away what is typed before its first read: it flushes its
# input once when the session starts, and prints "ed-readline-first" when
# that is done.  Typing at the first sight of the prompt lost the first
# command once in a handful of runs; so did, on a busy PC, typing half a
# second of the PC's time after the mark, when the mark came before the
# flush.)
if wait_for "hamsh\$ " && wait_for "ed-readline-first"; then
    sh 'echo hello from hamsh'
    # the boot's time line (kernel/boottime.ad), before anything else fills /dev/kmesg
    sh "grep 'boot: ' /dev/kmesg"
    sh 'ls /bin'
    sh 'ls /bin | wc'
    sh 'ls /bin | grep ha'
    sh 'ls /bin | grep h | head -2 | wc'
    sh 'echo builtin in a pipeline | wc'
    sh 'echo first line > /tmp/note'
    sh 'echo second line >> /tmp/note'
    sh 'cat /tmp/note'
    sh 'wc < /tmp/note'
    # the filters take a file argument too (Hamnix's read standard input only)
    sh 'wc /tmp/note'
    sh 'wc -l /tmp/note /tmp/note'
    sh 'head -1 /tmp/note | tr a-z A-Z'
    sh 'tail -1 /tmp/note | tr a-z A-Z'
    sh 'od /tmp/note | head -1'
    sh 'cut -c1-4 /tmp/note | tr a-z A-Z'
    sh 'uniq -c /tmp/note | grep second | tr a-z A-Z'
    sh 'wc /tmp/no-such-file'
    sh 'cat /tmp/note | grep second > /tmp/found'
    sh 'cat /tmp/found'
    sh 'cp /tmp/note /tmp/copy'
    sh 'mkdir /tmp/dir'
    sh 'ls /tmp'
    sh 'rm /tmp/note'
    sh 'cat /tmp/note'
    sh 'head -1 < /tmp/copy'
    shn '/bin/hello with two'      # no marker: the next line reads its status
    sh 'echo status was $status'
    sh 'cat /bin/hello | wc'
    sh 'no-such-command'
    sh 'ls /nowhere 2> /tmp/err'
    sh 'cat /tmp/err'
    # ls of a file lists it (2026-12-04: it printed the file's contents)
    sh 'ls /tmp/copy'
    sh 'ls -l /tmp/copy'
    sh 'ls -l /bin/cat'
    sh 'ls /tmp/copy /tmp/dir /bin/echo'
    # cp and mv of a directory (they copied its listing as a file's text)
    sh 'echo in-dir > /tmp/dir/f1'
    sh 'cp /tmp/dir /tmp/dcopy'
    sh 'cp -r /tmp/dir /tmp/dtree'
    sh 'cat /tmp/dtree/f1'
    sh 'mv /tmp/dir /tmp/dmoved'
    sh 'cat /tmp/dmoved/f1 | tr a-z A-Z | tr - _ ; ls -d /tmp/dir ; mv /tmp/dmoved /sd/dmoved'
    sh 'mv /tmp/copy /tmp/dtree'
    sh 'ls /tmp/dtree | sort | tr a-z A-Z'
    sh 'cp /tmp/dtree/f1 /tmp/dtree'
    sh 'cat /tmp/dtree/f1 | tr a-z A-Z'
    shn 'ptest peek 20000000'
    sh 'echo after the fault $status'
    # the kernel's message ring: the boot banner, the fault just reported, a
    # line a program writes (tr: not the console's own copy of the text)
    sh "grep 'Hamnix Micro 0' /dev/kmesg | tr a-z A-Z"
    sh "grep 'random: ' /dev/kmesg | tr a-z A-Z"
    sh "grep 'ptest. ended: unpriv' /dev/kmesg | tr a-z A-Z"
    sh 'echo kmesg-test-line > /dev/kmesg'
    sh 'grep kmesg-test /dev/kmesg | tr a-z A-Z'
    # /proc/N/syscall through trace (started stopped with "hang", then
    # "start"), a process may not trace itself, /proc/self/mem
    # (trace's records go to a file: on the console they share the screen
    # with hello's own output, and on a loaded host hello's "traced" came
    # before the exec line, which then did not start a line)
    sh 'trace hello traced 2> /tmp/trc ; cat /tmp/trc ; rm /tmp/trc'
    sh 'trace seq 1 60 > /dev/null 2> /tmp/tr'
    sh 'echo trace-lines ; wc -l < /tmp/tr ; grep -v lost /tmp/tr | wc -l ; rm /tmp/tr'
    sh 'cat /proc/self/syscall'
    sh 'ls /proc/self | grep -c -e syscall -e mem'
    sh 'ptest mem'
    # a process's second segment (kernel/proc.ad proc_seg); a freed one faults
    sh 'ptest seg'
    sh 'ptest segfree ; echo segfree $status'
    # the allocator's chain (user/rt/rt.ad sys_mmap; docs/handbook.md 5.3c):
    # megabytes for a 64 KB program from pieces, with a child process
    # behind its block; another process's piece is not ours (a fault); the
    # pieces of a process that ends are given back.  (No background job
    # here: the lines below find theirs as job [1].)
    sh 'ptest chain ; echo chain $status'
    sh 'ptest wall ; echo wall $status'
    sh 'ptest guard ; echo guard $status'
    sh 'ptest leak ; ptest pieces'
    # a file in / at its largest (FileMax: 2 MB here): the writer is told,
    # the file holds what fitted, and it can be removed
    sh 'grep FileMax /proc/meminfo'
    sh 'seq 1 320000 > /tmp/toobig ; wc -c < /tmp/toobig ; rm /tmp/toobig'
    # Ctrl-C: a program that loops for ever, then one that waits for input
    shn 'ptest loop'; sleep 1; say '\x03'
    sh 'echo interrupted $status'
    shn 'cat'; sleep 0.5; say 'typed to cat\r'; sleep 0.5; say '\x03'
    sh 'echo again $status'
    # the card
    sh 'ls /sd'
    sh 'cat /sd/README.TXT'
    sh 'cp /sd/PATTERN.BIN /tmp/pattern'
    sh 'cat /tmp/pattern | wc'
    sh 'cp /tmp/pattern /sd/BACK.BIN'
    sh 'cat /sd/BACK.BIN | wc'
    shn '/sd/DOCS/HELLO card'
    sh 'echo from the card $status'
    sh 'rm /sd/BACK.BIN'
    sh 'cat /sd/BACK.BIN'
    # a program redirected to and from a file on the card (the shell opens
    # the file as a channel and binds it at the program's /fd name: refused
    # for the card until 2026-12-08, "cannot redirect to this kind of file")
    sh 'cat /sd/README.TXT > /sd/REDIR.TXT ; echo card-redir-out $status'
    sh 'cat /proc/version >> /sd/REDIR.TXT ; echo card-redir-app $status'
    sh 'wc -l < /sd/REDIR.TXT > /tmp/rl ; echo card-redir-in $status $(cat /tmp/rl) $(wc -l < /sd/README.TXT)'
    sh 'grep -c Hamnix < /sd/REDIR.TXT ; cmp /sd/README.TXT /sd/REDIR.TXT ; echo card-redir-cmp $status'
    sh 'cat /sd/PATTERN.BIN > /sd/REDIR.BIN ; cmp /sd/PATTERN.BIN /sd/REDIR.BIN ; echo card-redir-40k $status $(wc -c < /sd/REDIR.BIN)'
    sh 'wc < /sd/NONE.TXT ; echo card-redir-none $status'
    sh 'rm /sd/REDIR.TXT /sd/REDIR.BIN /tmp/rl'
    # a folder's names looked up in another order than the last lookup's
    # (fs/fat.ad starts at the place of the name found last in a folder and
    # goes round, since 2026-12-17): forty long names, ls -l (in order),
    # then backwards, then after an rm and a create, here and there
    sh 'mkdir /sd/HINT ; for i in range(40) { echo v$i > "/sd/HINT/A long name $i.txt" } ; ls -l /sd/HINT | wc -l'
    sh 'for i in range(39, -1, -1) { cat "/sd/HINT/A long name $i.txt" >> /tmp/h1 } ; echo fat-hint-back $(tr "\\n" " " < /tmp/h1)'
    sh 'rm "/sd/HINT/A long name 20.txt" ; echo new > "/sd/HINT/A long name 40.txt" ; for i in [0, 39, 20, 40, 21, 19, 1] { cat "/sd/HINT/A long name $i.txt" >> /tmp/h2 } ; echo fat-hint-mixed $(tr "\\n" " " < /tmp/h2)'
    sh 'rm /tmp/h1 /tmp/h2 /sd/HINT/* ; rmdir /sd/HINT ; ls /sd'
    # a script file, written with the shell itself, run by a second hamsh
    sh "echo 'echo script started' > /tmp/s.hsh"
    sh "echo 'ls /bin | wc > /tmp/count' >> /tmp/s.hsh"
    sh "echo 'cat /tmp/count' >> /tmp/s.hsh"
    sh "echo 'n = 6 * 7' >> /tmp/s.hsh"
    sh "echo 'for w in [\"alpha\", \"beta\"] { echo script word \$w }' >> /tmp/s.hsh"
    sh "echo 'if n == 42 { echo script n is \$n }' >> /tmp/s.hsh"
    sh "echo 'echo script piped | wc' >> /tmp/s.hsh"
    sh "echo 'exit 5' >> /tmp/s.hsh"
    shn 'hamsh /tmp/s.hsh'
    sh 'echo script status $status'
    # ---- milestone 4: the rest of the shell, and more programs ----
    # a background job, `jobs`, and `kill PID` (a note written to /proc/PID/note)
    sh 'ptest loop &'
    sh 'jobs'
    bgpid="$(tr -d '\r' < $QLOG | sed -n 's/^\[1\] \([0-9][0-9]*\)$/\1/p' | tail -1)"
    sh 'ps'
    sh "kill ${bgpid:-0}"
    sleep 0.5
    sh 'echo job-ended-check'
    sh 'cat /proc/tasks > /tmp/tasks'
    sh 'grep -c ptest < /tmp/tasks'
    # two streams into one file
    sh 'ptest outerr > /tmp/both 2>&1'
    sh 'cat /tmp/both'
    sh 'wc < /tmp/both'
    # a function
    sh 'def greet(name) { echo hello $name from a function }'
    sh 'greet("world")'
    # history: up-arrow twice skips the marker command and recalls the line
    sh 'echo history-probe'
    say '\x1b[A\x1b[A\r'; sh 'echo after-history'
    # completion: a command name, then a path
    say 'ec\tcompleted-command\r'; sh 'echo after-completion'
    say 'cat /tmp/bo\t | wc\r'; sh 'echo after-path-completion'
    # Ctrl-C ends a whole pipeline, though the shell names no group for one
    shn 'ptest loop | cat | wc'; sleep 1; say '\x03'
    sh 'echo pipeline interrupted $status'
    sh 'cat /proc/tasks > /tmp/tasks2'
    sh 'grep -c ptest < /tmp/tasks2'
    # a here-document typed at the prompt (in 0.8 `cat << EOF` was cat on the console)
    shn 'cat << EOF'; sleep 0.3; shn 'a here-document line'; sleep 0.3; shn 'EOF'
    sh 'echo heredoc $status'
    # a here-document inside $( ), typed at the prompt: the `> ` prompt asks
    # for lines until the end word and the `)` (a `)` in the body is the body's)
    shn 'hd = $(tr a-z A-Z << EOF'; sleep 0.3; shn 'inside (the) body'; sleep 0.3; shn 'EOF'; sleep 0.3; shn ')'
    sh 'echo got $hd'
    # the everyday commands of 2026-12-01: built-ins (history env which clear
    # printf basename dirname, mount alone) and programs (uptime uname cmp)
    sh 'uptime'
    sh 'uname'
    sh 'uname -a'
    sh 'which ls cd exit nosuchcmd'
    sh 'which nosuchcmd ; echo which-status $status'
    sh 'which "" ; echo which-empty $status'
    sh 'env | grep PATH'
    sh "printf '%%s=%%03d|%%-3s|%%x %%c\\\\n' n 7 ab 255 zed"
    sh "printf '%%s,' one two three ; echo"
    sh 'basename /tmp/some-dir/my-file.txt .txt'
    sh 'dirname /tmp/some-dir/my-file.txt'
    sh 'echo history-mark-xyz'
    sh 'history | grep mark-xyz'
    sh 'clear | od'
    sh 'echo mount-list ; mount ; echo mount-list-end'
    # a redirection that cannot be opened: an error, status 1, the program not started
    shn 'cat < /no/such/file'
    sh 'echo no-input $status'
    # programs copied from Hamnix
    sh 'seq 5 > /tmp/n'
    sh 'cat /tmp/n | sort -r | head -2'
    sh 'echo pear > /tmp/u'
    sh 'echo pear >> /tmp/u'
    sh 'echo apple >> /tmp/u'
    sh 'sort < /tmp/u | uniq -c'
    sh 'echo Shout | tr a-z A-Z'
    sh 'echo abc | od'
    sh 'tail -2 < /tmp/n'
    sh 'echo left:mid:right > /tmp/c'
    sh 'cut -d ":" -f 2 < /tmp/c'
    sh 'echo through-tee | tee /tmp/teeout | wc'
    sh 'cat /tmp/teeout'
    sh 'mv /tmp/u /tmp/moved-u'
    sh 'touch /tmp/touched'
    sh 'ls /tmp'
    sh 'free'
    sh 'df'
    shn 'date'
    sh 'echo date-unset $status'
    sh 'setdate 1795780800'
    sh 'date'
    sh 'uptime'
    sh 'seq 5 > /tmp/n2 ; cmp /tmp/n /tmp/n2 ; echo cmp-same $status'
    sh 'echo 6 >> /tmp/n2 ; cmp /tmp/n /tmp/n2'
    sh 'seq 4 > /tmp/n3 ; echo 9 >> /tmp/n3 ; cmp /tmp/n /tmp/n3'
    sh 'cmp -s /tmp/n /tmp/n3 ; echo cmp-s $status'
    sh 'cmp /tmp/n /tmp/nothing-here ; echo cmp-missing $status'
    sh 'sleep 2'
    sh 'cat /proc/uptime'
    # the keyboard: text typed on the emulated key matrix (TCA8418 model ->
    # I2C -> driver -> key map -> console) instead of the UART
    shn 'keypress -n echo Typed On The Matrix 2026 x_y'; sleep 1.5    # nothing else is typed meanwhile
    sh 'echo after-keypress'
    # the editor: Hamnix's vi, driven by scripted keystrokes.  Insert three
    # lines (one corrected with DEL), write, delete the first line (dd), open
    # a line above (O), delete two characters at the end of the last line
    # (G $ x x), open a line below (o), write and quit (:wq).  Then again:
    # change something and leave without saving (:q is refused, :q! is not).
    shn 'vi /tmp/edit.txt'; sleep 0.8
    say 'ifirst line\rsecond lime\x7fne\rthird\x1b'; sleep 0.3
    say ':w\r'; sleep 0.3
    say 'ggdd'; sleep 0.2
    say 'Otop\x1b'; sleep 0.2
    say 'G$xx'; sleep 0.2
    say 'oappended via o\x1b'; sleep 0.2
    say ':wq\r'; sleep 0.5
    sh 'echo vi-status $status'
    sh 'wc < /tmp/edit.txt'
    sh 'cat /tmp/edit.txt'
    shn 'vi /tmp/edit.txt'; sleep 0.8
    say 'ddixyz\x1b'; sleep 0.2
    say ':q\r'; sleep 0.3
    say ':q!\r'; sleep 0.5
    sh 'wc < /tmp/edit.txt'
    # ---- milestone 5: namespaces ----
    sh 'mkdir /tmp/ua'; sh 'mkdir /tmp/ub'; sh 'mkdir /tmp/uc'; sh 'mkdir /tmp/un'
    sh 'echo from-a > /tmp/ua/shared'; sh 'echo only-a > /tmp/ua/afile'
    sh 'echo from-b > /tmp/ub/shared'; sh 'echo only-b > /tmp/ub/bfile'
    sh 'cat /proc/self/ns | wc'
    # `ns { }` is rfork(RFPROC|RFNAMEG): a bind made in the child ...
    sh 'ns { bind /tmp/ua /tmp/un ; cat /tmp/un/afile ; cat /proc/self/ns | wc }'
    # ... is not the parent's
    sh 'cat /tmp/un/afile'
    sh 'cat /proc/self/ns | wc'
    # a union of two directories: order, merged listing, where a create goes
    sh 'bind /tmp/ua /tmp/un'
    sh 'bind -a /tmp/ub /tmp/un'
    sh 'ls /tmp/un'
    sh 'ls /tmp/un | wc'
    sh 'cat /tmp/un/shared'
    sh 'cat /tmp/un/bfile'
    sh 'echo made-here > /tmp/un/created'
    sh 'ls /tmp/ua | wc'
    sh 'bind -bc /tmp/uc /tmp/un'
    sh 'echo in-c > /tmp/un/cfile'
    sh 'ls /tmp/uc'
    sh 'cat /proc/self/ns'
    # the text of /proc/self/ns, run in an empty namespace, builds the same one
    sh 'cat /proc/self/ns > /tmp/ns.saved'
    sh "echo 'ns clean {' > /tmp/replay.hsh"
    sh 'cat /tmp/ns.saved >> /tmp/replay.hsh'
    sh "echo 'cat /proc/self/ns > /tmp/ns.replayed' >> /tmp/replay.hsh"
    sh "echo '}' >> /tmp/replay.hsh"
    sh "echo 'exit 0' >> /tmp/replay.hsh"
    shn 'hamsh /tmp/replay.hsh'
    sh 'echo replay-status $status'
    sh 'echo saved-ns-follows'; sh 'cat /tmp/ns.saved'
    sh 'echo replayed-ns-follows'; sh 'cat /tmp/ns.replayed'
    sh 'echo ns-texts-end'
    # another process has its own: a job started before a bind does not get it
    sh 'ptest loop &'
    nspid="$(tr -d '\r' < $QLOG | sed -n 's/^\[[0-9]*\] \([0-9][0-9]*\)$/\1/p' | tail -1)"
    sh 'bind /tmp/ub /tmp/late'
    sh "cat /proc/${nspid:-0}/ns | grep /tmp | wc"
    sh 'cat /proc/self/ns | grep /tmp | wc'
    sh "kill ${nspid:-0}"
    sleep 0.5
    sh 'unmount /tmp/late'
    sh 'unmount /tmp/un'
    sh 'cat /tmp/un/shared'
    # bind over /bin replaces a program for one process only
    sh 'mkdir /tmp/mybin'
    sh 'cp /bin/hello /tmp/mybin/seq'
    sh 'ns { bind -b /tmp/mybin /bin ; seq 7 }'
    sh 'seq 7 | tail -1'
    # a namespace built from nothing (a template, entered later)
    sh "box = ns clean { bind '#t/tmp/ua' / ; bind '#r' /bin }"
    sh 'enter box { ls / | wc }'
    sh 'enter box { cat /tmp/copy }'
    # `with bind` in the shell itself, undone at the closing brace
    sh 'with bind("/tmp/ub", "/tmp/un") as p { cat /tmp/un/bfile | tr a-z A-Z }'
    sh 'cat /tmp/un/bfile'
    sh 'bind /nonexistent /tmp/un'
    # ---- milestone 5: drivers as files.  tests/scripts/devices.hsh, typed
    # into a file and run by a second shell, drives the emulated sensor, the
    # I2C bus and the GPIO pins with echo and cat
    while IFS= read -r line; do
        case "$line" in \#*|"") continue;; esac
        sh "echo '$line' >> /tmp/dev.hsh"
    done < tests/scripts/devices.hsh
    shn 'hamsh /tmp/dev.hsh'
    sh 'echo devices-script $status'
    sh 'echo Shown-On-Panel > /dev/screen/text'
    sh 'cat /dev/screen/text | grep "^Shown"'
    sh 'cat /dev/screen/data | wc'
    shn 'echo echo Typed-Via-Dev-Keys > /dev/keys'; sleep 1.5
    sh 'echo after-dev-keys'
    sh 'ls /dev | wc'
    # ---- milestone 5: 9P.  (c) Hamnix's demo server and exportfs, posted in
    # /srv by themselves and mounted by the shell; (a) the kernel's client
    # behind every name below the mount points
    sh 'help'
    sh 'p9srv_demo post demo &'
    demopid="$(tr -d '\r' < $QLOG | sed -n 's/^\[[0-9]*\] \([0-9][0-9]*\)$/\1/p' | tail -1)"
    sh 'sleep 1'
    sh 'ls /srv'
    sh 'mount /srv/demo /n/demo'
    sh 'cat /n/demo/hello'
    sh 'cat /proc/self/ns | grep demo'
    sh 'unmount /n/demo'
    sh 'cat /n/demo/hello'
    sh 'mount /srv/demo /n/d2 as dlabel'
    sh 'cat /n/d2/hello | tr a-z A-Z'
    sh 'cat /proc/self/ns | grep d2'
    sh 'unmount dlabel'
    sh "kill ${demopid:-0}"
    sh 'rm /srv/demo'
    sh 'mkdir /tmp/ex'
    sh 'echo exported-one > /tmp/ex/a'
    sh 'mkdir /tmp/ex/sub'
    sh 'echo exported-deep > /tmp/ex/sub/d'
    sh 'exportfs -s ex /tmp/ex &'
    expid="$(tr -d '\r' < $QLOG | sed -n 's/^\[[0-9]*\] \([0-9][0-9]*\)$/\1/p' | tail -1)"
    sh 'sleep 1'
    sh 'mount /srv/ex /n/ex'
    sh 'echo p9-list ; ls /n/ex'
    # milestone 6: /proc/self/ns with a mount line in it, replayed in a
    # clean namespace by a second shell (the server is still posted)
    sh 'cat /proc/self/ns > /tmp/ns.m'
    sh "echo 'ns clean {' > /tmp/r9.hsh"
    sh 'cat /tmp/ns.m >> /tmp/r9.hsh'
    sh "echo 'cat /proc/self/ns > /tmp/ns.r' >> /tmp/r9.hsh"
    sh "echo 'echo p9-replayed ; cat /n/ex/a' >> /tmp/r9.hsh"
    sh "echo '}' >> /tmp/r9.hsh"
    sh "echo 'exit 0' >> /tmp/r9.hsh"
    shn 'hamsh /tmp/r9.hsh'
    sh 'echo p9-ns-saved ; cat /tmp/ns.m ; echo p9-ns-saved-end'
    sh 'echo p9-ns-replayed ; cat /tmp/ns.r ; echo p9-ns-replayed-end'
    sh 'cat /n/ex/a /n/ex/sub/d'
    sh 'echo through-the-mount > /n/ex/new'       # a built-in's redirection: open with create
    sh 'echo appended >> /n/ex/new'
    sh 'echo p9-new ; cat /tmp/ex/new'
    sh 'seq 5 > /n/ex/five'                       # a program's: openchan, bound at its /fd/1
    sh 'seq 6 9 >> /n/ex/five'
    sh 'echo p9-five ; wc < /n/ex/five'
    sh 'ls /nonexistent > /n/ex/errs 2>&1'
    sh 'echo p9-errs ; cat /tmp/ex/errs'
    sh 'cp /bin/hello /n/ex/hello'
    sh '/n/ex/hello ran-from-9p'
    sh 'mkdir /n/ex/made'
    sh 'rm /n/ex/a'
    sh 'mv /n/ex/new /n/ex/renamed'
    sh 'echo p9-after ; ls /tmp/ex'
    sh 'cat /n/ex/gone'
    # a mount as a union member, and a mount made in a child's namespace
    sh 'mkdir /tmp/loc'
    sh 'echo local-file > /tmp/loc/lfile'
    sh 'bind /tmp/loc /tmp/u9'
    sh 'mount -a /srv/ex /tmp/u9'
    sh 'echo p9-union ; ls /tmp/u9 | wc ; cat /tmp/u9/lfile /tmp/u9/sub/d'
    sh 'cat /proc/self/ns | grep u9'
    # a union bind or mount at a directory nothing is bound at keeps the
    # directory as a member (Plan 9's rule, 2026-12-09); unmount restores it
    sh 'mkdir /tmp/pu ; echo mine > /tmp/pu/own ; mkdir /tmp/pv ; echo theirs > /tmp/pv/other ; echo theirs > /tmp/pv/own'
    sh 'bind -a /tmp/pv /tmp/pu ; echo p9rule-a ; ls -U /tmp/pu ; cat /tmp/pu/own ; cat /proc/self/ns | grep /tmp/pu'
    sh 'unmount /tmp/pu ; bind -b /tmp/pv /tmp/pu ; echo p9rule-b ; ls -U /tmp/pu ; cat /tmp/pu/own ; unmount /tmp/pu ; ls /tmp/pu'
    sh 'bind -ac /tmp/pv /tmp/pu ; echo viac > /tmp/pu/created ; unmount /tmp/pu ; echo p9rule-c ; ls /tmp/pu ; cat /tmp/pv/created'
    sh 'bind -a /tmp/pv /tmp/pu ; touch /tmp/pu/new || echo p9rule-n ; echo more >> /tmp/pu/other ; cat /tmp/pv/other ; mkdir /tmp/pu/d ; ls /tmp/pu | wc ; unmount /tmp/pu'
    sh 'bind -c /tmp/pu /tmp/pu ; bind -a /tmp/pv /tmp/pu ; echo p9rule-s ; echo here > /tmp/pu/self ; unmount /tmp/pu ; cat /tmp/pu/self ; rm /tmp/pu/self ; ls /tmp/pv | wc ; echo theirs > /tmp/pv/other'
    sh 'mount -a /srv/ex /tmp/pu ; echo p9rule-m ; ls /tmp/pu | wc ; cat /tmp/pu/own /tmp/pu/sub/d ; unmount /tmp/pu ; ls /tmp/pu'
    sh 'rm /tmp/pv/created ; rm /tmp/pv/other ; rm /tmp/pv/own ; rm /tmp/pu/own ; rm /tmp/pv ; rm /tmp/pu'
    # milestone 6: one mount, several processes at the same moment: three
    # background copies of a 59 KB file and one in the foreground, then two
    # writers at once
    sh 'seq 11000 > /tmp/ex/big'
    sh 'cat /n/ex/big > /tmp/c1 &'
    sh 'cat /n/ex/big > /tmp/c2 &'
    sh 'cat /n/ex/big | wc > /tmp/c3 &'
    sh 'cat /n/ex/big > /tmp/c4'
    sh 'sleep 2'
    sh 'echo p9-four ; wc < /tmp/c1 ; wc < /tmp/c2 ; cat /tmp/c3 ; wc < /tmp/c4'
    sh 'seq 3000 > /n/ex/w1 &'
    sh 'seq 4000 > /n/ex/w2'
    sh 'sleep 1'
    sh 'echo p9-two ; wc < /tmp/ex/w1 ; wc < /tmp/ex/w2'
    sh 'rm /tmp/ex/big /tmp/ex/w1 /tmp/ex/w2 /tmp/c1 /tmp/c2 /tmp/c4'
    sh 'unmount /tmp/u9'
    sh 'ns { mount /srv/ex /n/inner ; cat /n/inner/sub/d | tr a-z A-Z }'
    sh 'cat /n/inner/sub/d'
    # the server ends while it is mounted: an error, not a hang
    sh "kill ${expid:-0}"
    sh 'sleep 1'
    sh 'cat /n/ex/sub/d'
    sh 'unmount /n/ex'
    sh 'rm /srv/ex'
    sh 'echo p9-srv-empty ; ls /srv ; echo p9-srv-end'
    # exportfs leaves by itself when its connection is closed
    sh 'exportfs -s ex2 /tmp/ex &'
    sh 'sleep 1'
    sh 'mount /srv/ex2 /n/ex2'
    sh 'cat /n/ex2/sub/d | wc'
    sh 'unmount /n/ex2'
    sh 'rm /srv/ex2'
    sh 'sleep 1'
    sh 'echo p9-jobs ; jobs ; echo p9-jobs-end'
    # (a) over a serial device: the PC's directory, served by tools/hm9pd.py
    # on the board's second serial line, posted in /srv with srv and mounted
    sh 'srv /dev/eia1 pc'
    sh 'mount /srv/pc /n/pc'
    sh 'echo p9-pc ; ls /n/pc ; cat /n/pc/readme /n/pc/sub/d'
    sh 'echo made-on-the-device > /n/pc/from-device'
    sh 'seq 3 >> /n/pc/from-device'
    sh 'mkdir /n/pc/newdir'
    sh 'cp /bin/hello /n/pc/hello'
    sh '/n/pc/hello ran-from-the-pc'
    sh 'cat /proc/self/ns | grep /n/pc'
    # milestone 6: a server that does not answer.  The PC's file is a FIFO
    # nobody writes to, so hm9pd.py hangs in its open.  Ctrl-C ends the cat
    # that waits; a second user of the mount is held up by the same request
    # and can be interrupted as well; when the PC answers at last, the old
    # reply is read away, the fid the first cat could not clunk is clunked,
    # and the mount works.
    mkfifo $PCDIR/slow
    shn 'cat /n/pc/slow'; sleep 1; say '\x03'
    sh 'echo p9-int $status'
    shn 'cat /n/pc/sub/d'; sleep 1; say '\x03'
    sh 'echo p9-int2 $status'
    ( echo late > $PCDIR/slow ) & sleep 1
    sh 'echo p9-recovered ; cat /n/pc/sub/d ; cat /n/pc/readme'
    sh 'rm /n/pc/readme'
    sh 'unmount /n/pc'
    sh 'cat /n/pc/sub/d'
    sh 'mount /srv/pc /n/again'
    sh 'cat /n/again/sub/d | tr a-z A-Z'
    sh 'unmount /n/again'
    kill $PCPID 2>/dev/null; wait $PCPID 2>/dev/null
    sh 'mount /srv/pc /n/dead'
    sh 'rm /srv/pc'
    sh 'echo p9-ps ; ps | grep exportfs ; echo p9-ps-end'
    # ---- threads in a process; 9P with many requests at once (2026-12-03) ----
    # thrtest: locks, semaphores, threadint, shared files, how a process with
    # threads ends; p9test: a late answer that holds up nobody, Tflush, three
    # reads waiting at once beside a fourth request, six servers mounted
    sh 'thrtest'
    sh 'thrtest bench'
    sh 'thrtest seg'
    sh 'p9test'
    sh 'cat /proc/9p'
    # ---- milestone 6: notes, /proc/<pid>/ctl ----
    # the whole of it from a test program that posts notes to its children
    sh 'notetest'
    # one more case needs a console nobody types at: a note to a process
    # that is blocked reading it
    shn 'notetest cons'; sleep 3
    sh 'echo cons-status $status'
    # Ctrl-C is the note "interrupt" for the foreground program: one with a
    # handler takes it and goes on
    shn 'notetest catch'; sleep 1; say '\x03'
    sh 'echo caught-status $status'
    # a note written with the shell's echo
    sh 'notetest catch &'
    npid="$(tr -d '\r' < $QLOG | sed -n 's/^\[[0-9]*\] \([0-9][0-9]*\)$/\1/p' | tail -1)"
    sh "echo from-the-shell > /proc/${npid:-0}/note"
    sleep 0.5
    sh 'echo note-jobs ; jobs ; echo note-jobs-end'
    # stop, as ps shows it, and kill, which no handler catches
    sh 'notetest catch &'
    npid="$(tr -d '\r' < $QLOG | sed -n 's/^\[[0-9]*\] \([0-9][0-9]*\)$/\1/p' | tail -1)"
    sh "echo stop > /proc/${npid:-0}/ctl"
    sh 'cat /proc/tasks > /tmp/tasks3'
    sh 'grep notetest < /tmp/tasks3'
    sh "ls /proc/${npid:-0}"
    sh "echo kill > /proc/${npid:-0}/note"
    sleep 0.5
    sh 'echo kill-jobs ; jobs ; echo kill-jobs-end'
    # ---- milestone 6: services (the shell's supervisor, /proc/svc) ----
    sh 'mkdir /etc/services.d'
    sh 'echo "name: tick" > /etc/services.d/tick.svc'
    sh 'echo "ns: init" >> /etc/services.d/tick.svc'
    sh 'echo "exec: /bin/sleep 100" >> /etc/services.d/tick.svc'
    sh 'echo "restart: on-failure" >> /etc/services.d/tick.svc'
    sh 'svc start tick'
    sh 'svc status'
    sh 'echo svc-list ; ls /proc/svc ; cat /proc/svc/tick'
    # a request from "any process" through the supervisor's mailbox
    sh 'echo "stop tick" > /proc/svc/ctl'
    sleep 1.5
    sh 'echo svc-stopped ; cat /proc/svc/tick'
    # a service that ends is started again (restart: always), and its
    # output goes to /var/log/svc/NAME.log when that directory exists
    sh 'mkdir /var ; mkdir /var/log ; mkdir /var/log/svc'
    sh 'echo "name: again" > /etc/services.d/again.svc'
    sh 'echo "ns: init" >> /etc/services.d/again.svc'
    sh 'echo "exec: /bin/echo said by a service" >> /etc/services.d/again.svc'
    sh 'echo "restart: always" >> /etc/services.d/again.svc'
    sh 'echo "backoff_ms: 500" >> /etc/services.d/again.svc'
    sh 'svc start again'
    sleep 4
    sh 'svc status again'
    sh 'svc stop again'
    sh 'grep -c said < /var/log/svc/again.log'
    sh 'echo svc-end ; svc status'
    # runlevels (docs/services.md, 2026-12-11): the boot shell entered the
    # default one (3: no /etc/runlevel) without a word; init 4 runs
    # /etc/rc.d/rc.4 (whose own `init 5` is refused by the guard), starts
    # the enabled services of level 4 -- one that fails at once is tried
    # again with a growing pause, not in a loop -- and init 3 stops them;
    # enable and disable rewrite the definition; a level out of range
    sh 'echo rl-start ; runlevel ; init'
    sh 'echo "name: lv4" > /etc/services.d/lv4.svc ; echo "ns: init" >> /etc/services.d/lv4.svc ; echo "exec: /bin/sleep 300" >> /etc/services.d/lv4.svc'
    sh 'echo "runlevel: 4" >> /etc/services.d/lv4.svc ; echo "enabled: yes" >> /etc/services.d/lv4.svc'
    sh 'echo "name: bad" > /etc/services.d/bad.svc ; echo "ns: init" >> /etc/services.d/bad.svc ; echo "exec: /bin/cat /nonexistent" >> /etc/services.d/bad.svc'
    sh 'echo "runlevel: 4" >> /etc/services.d/bad.svc ; echo "enabled: yes" >> /etc/services.d/bad.svc'
    sh 'echo "backoff_ms: 200" >> /etc/services.d/bad.svc ; echo "backoff_max_ms: 800" >> /etc/services.d/bad.svc'
    sh 'mkdir /etc/rc.d ; echo "echo rc4-ran ; init 5" > /etc/rc.d/rc.4'
    sh 'echo rl-4 ; init 4'
    sleep 3
    sh 'echo rl-4-status ; runlevel ; svc status lv4 ; svc status bad'
    sh 'echo rl-3 ; init 3'
    sleep 1
    sh 'echo rl-3-status ; svc status lv4 ; svc status bad ; svc status tick'
    sh 'echo rl-enable ; svc enable tick ; cat /etc/services.d/tick.svc'
    sh 'echo rl-disable ; svc disable tick ; grep enabled /etc/services.d/tick.svc'
    sh 'echo rl-range ; init 7 ; telinit x ; runlevel'
    # services the next boot shell takes over (2026-12-23): keep and gone
    # run at levels 3 and 4; at the exit below gone's process is killed on
    # the exit's own line (the shell does not look between the commands of
    # a line), so the next boot shell finds keep running (its child now,
    # the same process) and gone ended (started again)
    sh 'for n in ["keep", "gone"] { f = "/etc/services.d/" + n + ".svc" ; echo "name: $n" > $f ; echo "ns: init" >> $f ; echo "exec: /bin/sleep 600" >> $f ; echo "restart: on-failure" >> $f ; echo "backoff_ms: 200" >> $f ; echo "runlevel: 3 4" >> $f ; echo "enabled: yes" >> $f }'
    sh 'svc start keep ; svc start gone ; echo to-before ; svc status keep ; svc status gone'
    # more definitions than the supervisor has room for (SVC_MAX, 32)
    sh 'for i in range(34) { f = "/etc/services.d/m" + str(i) + ".svc" ; echo "name: m$i" > $f ; echo "ns: init" >> $f ; echo "exec: /bin/sleep 1" >> $f }'
    sh 'echo rl-max ; init 3 ; svc status | wc -l ; svc start m33 ; svc start m0 ; svc start m1'
    sh 'rm /etc/services.d/m*.svc /etc/services.d/bad.svc ; ls /etc/services.d | wc -l'
    # the default runlevel is /etc/runlevel: the next boot shell (after the
    # exit below) enters 4 and starts lv4 without being asked
    sh 'echo 4 > /etc/runlevel'
    # power: how often the processor wakes while the system idles at the
    # prompt of a sleeping command, tickless and with the periodic tick;
    # then suspend, ended by a key and by its timer
    sh 'idlestat 3'
    sh 'idlestat 3 -p'
    shn 'suspend 30'; sleep 1.5; say '\r'
    sh 'echo after-suspend'
    sh 'suspend 2 -n'
    # history survives the shell: exit, init starts another, up-arrow recalls
    sh 'echo persistent-history-probe'
    say 'g = open("/proc/svc/gone").read().split()[3].split("=")[1] ; echo kill > /proc/$g/ctl ; exit\r'
    wait_for "starting another" || bad "init did not start another shell after exit"
    wait_for "hamsh\$ " 2 || bad "no prompt from the second shell"
    # (its first read, not half a second after its prompt: the shell throws
    # away what was typed before that, as above; on a busy PC the half
    # second ended first and the recalled line and the command after it were
    # lost: 2026-12-15, make test-m4 with three gates and a build beside it)
    wait_for "ed-readline-first" 2 || bad "the second shell never read its input"
    say '\x1b[A\x1b[A\x1b[A\r'; sh 'echo after-reload'
    sh 'echo rl-boot ; runlevel ; svc status lv4'
    sh 'sleep 1 ; echo to-after ; svc status keep ; svc status gone ; ps ; echo to-ps-end'
    sh 'rm /etc/runlevel /etc/rc.d/rc.4 ; init 3'
    sleep 1
    sh 'echo rl-boot-3 ; runlevel ; svc status lv4'
    # history: twelve commands, then the tenth-previous one recalled with
    # the crypto's known-answer tests, on a board that has them (qemu-m4:
    # the Feather's Cortex-M4F; lib/crypto/kat.ad, docs/net.md)
    if [ -f $B/user/cryptotest ]; then sh 'cryptotest'; fi
    # ten Up keys and run again
    for i in 01 02 03 04 05 06 07 08 09 10 11 12; do say "echo hist-$i\\r"; sleep 0.15; done
    sleep 0.5
    say '\x1b[A\x1b[A\x1b[A\x1b[A\x1b[A\x1b[A\x1b[A\x1b[A\x1b[A\x1b[A\r'
    sh 'echo hist-end'
    # for the display check below: one character printed alone while the
    # panel is idle is a partial refresh, whatever the PC's speed (the two
    # sleeps are the board's time: the first lets the full refresh of the
    # scrolled screen end, 1.5 s on the fake panel)
    sh 'printf a ; sleep 3 ; printf b ; sleep 1 ; echo'
    # the terminal's size as a file, per namespace group (/dev/wctl); the
    # plumber: its rules, a message to a port an application reads, the
    # rule's command when nobody does (drivers/plumb.ad, user/progs/plumb.ad)
    sh 'echo wctl-default $(cat /dev/wctl)'
    sh 'echo size 100 30 > /dev/wctl ; echo wctl-set $(cat /dev/wctl)'
    sh 'ns { echo size 40 10 > /dev/wctl ; echo wctl-in-ns $(cat /dev/wctl) } ; echo wctl-after-ns $(cat /dev/wctl)'
    sh 'echo wctl-python ${__import__("os").get_terminal_size()}'
    sh 'echo hide > /dev/wctl ; echo wctl-hide $status'
    sh 'echo size 80 25 > /dev/wctl'
    sh 'ls /mnt/plumb > /tmp/pls ; echo plumb-ls $(grep -c . /tmp/pls) $(grep -c "^send$" /tmp/pls) $(grep -c "^music$" /tmp/pls) ; rm /tmp/pls'
    sh 'grep mp3 /mnt/plumb/rules'
    sh "printf '*.txt edit echo plumbed-by-rule \$file\\\\ndir files\\\\n' > /mnt/plumb/rules ; cat /mnt/plumb/rules"
    sh 'echo text > /tmp/pl.txt ; plumb /tmp/pl.txt ; echo plumb-cmd $status'
    sh 'cd /tmp ; plumb pl.txt ; cd /'
    sh 'plumb /tmp/both ; echo plumb-norule $status'
    sh 'plumb -p music /tmp/pl.txt ; echo plumb-noreader $status'
    sh 'cat /mnt/plumb/edit ; plumb /tmp/pl.txt ; echo plumb-sent $status ; echo plumb-got $(cat /mnt/plumb/edit) ; echo plumb-empty x$(cat /mnt/plumb/edit)x'
    sh 'cat /mnt/plumb/files ; plumb /tmp ; echo plumb-dir $status $(cat /mnt/plumb/files)'
    # a port is a queue: eight messages wait in order, a ninth is refused
    sh 'cat /mnt/plumb/music ; for i in range(8): { echo music /tmp/q$i > /mnt/plumb/send ; echo plumb-queued $i $status } ; plumb -p music /tmp/pl.txt ; echo plumb-full $status'
    sh 'echo plumb-read ; cat /mnt/plumb/music ; echo plumb-read-end ; echo plumb-again x$(cat /mnt/plumb/music)x'
    # a pasted block: 60 command lines in one write, more than the console's
    # input ring would hold if the sender were not held off
    paste=""; for i in $(seq -w 1 60); do paste="${paste}echo paste line x$i >> /tmp/paste\\r"; done
    say "$paste"
    sh 'wc < /tmp/paste'
    sh 'cat /proc/console'          # printed below if the paste lost something: which rule ate it
    sh 'wc < /tmp/paste'            # (again: the display check wants the count in the last frame)
    say 'halt 0\r'
else
    bad "the shell never printed its prompt"
fi
qemu_wait; rc=$?
# what the console showed: the line editor rewrites a line with CR, so keep
# what follows the last one, and drop the escape sequences
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/shell.out > $B/shell.txt
cat $B/shell.txt
S=$B/shell.txt
NPROG="$(echo $(grep -c . <<< "$(ls $B/user | grep -v '\.')"))"
[ $rc -eq 0 ] && ok "shell: 'halt 0' ended the run with status 0" || bad "shell: exit status $rc"
expect "shell: banner of the system image" $S '^Hamnix Micro 0\.[0-9]+ \(milestone [0-9]+\)'
expect "shell: hamsh's own banner (it is running as a process)" $S "^hamsh . Hamnix shell"
expect "shell: a built-in" $S '^hello from hamsh$'
expect "wctl: the terminal's size as a file: the console's while nobody said one" $S '^wctl-default 80 25$'
expect "wctl: size COLS ROWS says it" $S '^wctl-set 100 30$'
expect "wctl: the size belongs to the namespace group: said inside ns { }, it is that block's" $S '^wctl-in-ns 40 10$'
expect "wctl: ... and the shell's own is as it was" $S '^wctl-after-ns 100 30$'
expect "wctl: Python reads it: os.get_terminal_size()" $S '^wctl-python 100 30$'
expect "wctl: rio's window words are refused" $S '^wctl-hide 1$'
expect "plumb: /mnt/plumb has the rules, send and the five ports" $S '^plumb-ls 7 1 1$'
expect "plumb: the built-in rules send sound files to Music" $S '^\*\.mp3 music play \$file$'
expect "plumb: the rules can be replaced" $S '^\*\.txt edit echo plumbed-by-rule \$file$'
expect "plumb: no application reads the port: plumb runs the rule's command, \$file the path" $S '^plumbed-by-rule /tmp/pl\.txt$'
expect "plumb: ... with the command's status" $S '^plumb-cmd 0$'
# the shell plumb starts for the rule's command (hamsh -c) prints nothing of
# its own: until 2026-12-08 its five bring-up marks ([hamsh:_start hit],
# [hamsh:stage-01] .. 04) came before the command's output on the terminal
nmarks="$(awk '/^\*\.txt edit echo plumbed-by-rule / { on = 1; n = 0; next } on && /^\[hamsh:/ { n++ } /^plumb-cmd 0$/ { if (on) { print n + 0; exit } }' $S)"
[ "$nmarks" = 0 ] && ok "plumb: ... and nothing of the shell that ran it (no bring-up marks on the terminal)" || bad "plumb: the rule's command came with ${nmarks:-no transcript: ?} lines of the shell's bring-up marks ([hamsh:...])"
[ "$(grep -c '^plumbed-by-rule /tmp/pl\.txt$' $S)" = 2 ] && ok "plumb: a relative name is sent as the whole path" || bad "plumb: 'cd /tmp ; plumb pl.txt' did not plumb /tmp/pl.txt"
expect "plumb: a name no rule matches is refused" $S '^plumb: no rule of /mnt/plumb/rules matches /tmp/both$'
expect "plumb: ... status 1" $S '^plumb-norule 1$'
expect "plumb: -p PORT with nobody reading it is refused" $S '^plumb: music: no application reads that port$'
expect "plumb: ... status 1" $S '^plumb-noreader 1$'
expect "plumb: a port that is read takes the message" $S '^plumb-sent 0$'
expect "plumb: ... its reader gets the path" $S '^plumb-got /tmp/pl\.txt$'
expect "plumb: ... once" $S '^plumb-empty xx$'
expect "plumb: a directory goes to the port files" $S '^plumb-dir 0 /tmp$'
[ "$(grep -c '^plumb-queued [0-7] 0$' $S)" = 8 ] && ok "plumb: a port is a queue: eight messages sent before any was read are all taken (status 0 each)" || bad "plumb: eight messages to a port nobody read meanwhile: $(grep '^plumb-queued' $S | tr '\n' ' ')"
expect "plumb: a ninth is refused, with the reason" $S '^plumb: music: 8 messages wait at the port already$'
expect "plumb: ... status 1" $S '^plumb-full 1$'
[ "$(sed -n '/^plumb-read$/,/^plumb-read-end$/p' $S | tr '\n' ' ')" = "plumb-read /tmp/q0 /tmp/q1 /tmp/q2 /tmp/q3 /tmp/q4 /tmp/q5 /tmp/q6 /tmp/q7 plumb-read-end " ] && grep -q '^plumb-again xx$' $S && ok "plumb: ... and the reader gets the eight in the order sent, then nothing" || bad "plumb: the queue read back: $(sed -n '/^plumb-read$/,/^plumb-read-end$/p' $S | tr '\n' ' ') $(grep '^plumb-again' $S)"
if [ -f $B/user/cryptotest ]; then
    expect "crypto: every known-answer test of lib/crypto passes on this machine ($(grep -c '^kat: ok' $S) checks: cryptotest)" $S '^cryptotest: all passed$'
fi
expect "shell: ls /bin lists the programs (an external command found through PATH)" $S '^hamsh$'
expect "shell: ls | wc counts the $NPROG programs" $S "^$NPROG $NPROG [0-9]+\$"
expect "shell: ls | grep" $S '^halt$'
expect "shell: a four-stage pipeline" $S '^2 2 [0-9]+$'
expect "shell: a built-in as the first stage of a pipeline" $S '^1 4 22$'
expect "shell: > and >> to a file, read back with cat" $S '^second line$'
expect "shell: < from a file" $S '^2 4 23$'
expect "tools: wc FILE counts the file and names it" $S '^2 4 23 /tmp/note$'
expect "tools: wc -l FILE FILE ends with a total" $S '^4 total$'
expect "tools: head -1 FILE" $S '^FIRST LINE$'
expect "tools: tail -1 FILE" $S '^SECOND LINE$'
expect "tools: od FILE" $S '^66 69 72 73 74 20 6c 69 6e 65 0a 73 65 63 6f 6e$'
expect "tools: cut -c1-4 FILE" $S '^SECO$'
expect "tools: uniq -c FILE" $S '^ *1 SECOND LINE$'
expect "tools: wc of a missing file says so" $S '^wc: cannot open /tmp/no-such-file: file does not exist$'
nsec="$(grep -c '^second line$' $S)"
[ "$nsec" = 2 ] && ok "shell: pipeline into a redirection (cat | grep > file), read back" || bad "shell: 'second line' seen $nsec times, expected 2"
expect "shell: cp, mkdir, ls /tmp" $S '^copy$'
expect "shell: mkdir" $S '^dir$'
expect "shell: rm, then cat fails with the kernel's error string" $S '^cat: cannot open /tmp/note: .*file does not exist'
expect "shell: head" $S '^first line$'
expect "shell: arguments reach a program" $S '^  arg: two$'
expect "shell: the exit status of a program (argc = 3)" $S '^status was 3$'
expect "shell: a binary file through a pipe, byte count intact" $S "^[0-9]+ [0-9]+ $(stat -c %s $B/user/hello)\$"
expect "shell: unknown command" $S '^hamsh: command not found: no-such-command$'
bt="$(grep -a '^boot: [0-9]* us ' $S | tr -d '\r')"
bn="$(echo "$bt" | grep -c .)"
if [ "$bn" -ge 10 ] && echo "$bt" | head -1 | grep -q 'kernel: banner printed' && echo "$bt" | tail -1 | grep -q "console: first read" \
   && echo "$bt" | awk '{ if ($2 < last) bad = 1; last = $2 } END { exit bad }'; then
    ok "boot time line in /dev/kmesg: $bn stages, from the banner to the shell's first console read at $(echo "$bt" | tail -1 | awk '{print $2}') us (QEMU's clock), never going back"
else
    bad "boot time line in /dev/kmesg: $bn lines: $(echo "$bt" | tr '\n' '|')"
fi
expect "shell: 2> redirects the error stream" $S '^ls: /nowhere: no such file or directory$'
expect "ls: a file is listed as its name, not printed" $S '^/tmp/copy$'
expect "ls -l: a file's one long line" $S '^-rw-r--r-- hmicro [0-9]+	/tmp/copy$'
expect "ls -l of a program is its line, not the program" $S '^-r-xr-xr-x hmicro [0-9]+	/bin/cat$'
expect "ls with several paths: the files, then each directory under its name" $S '^/tmp/dir:$'
expect "cp refuses a directory without -r" $S '^cp: /tmp/dir is a directory \(not copied; cp -r copies it\)$'
expect "cp -r copies a /tmp directory as a directory" $S '^in-dir$'
expect "mv renames a directory of / (the kernel's rename: nothing is copied)" $S '^IN_DIR$'
expect "... the old name is gone" $S '^ls: /tmp/dir: no such file or directory$'
expect "mv refuses to move a directory to another file system, with the reason" $S '^mv: /tmp/dmoved is a directory \(not moved: .*; cp -r and rm -r move one between file systems\)$'
expect "mv of a file onto a directory puts it inside" $S '^COPY$'
expect "cp of a file onto its own directory is refused" $S '^cp: /tmp/dtree/f1 and /tmp/dtree/f1 are the same file \(not copied\)$'
expect "... and the file is not emptied" $S '^IN-DIR$'
expect "shell: a faulting program is ended with a report" $S "process [0-9]+ 'ptest' ended: unprivileged access violation at 0x20000000"
expect "shell: ... and the shell carries on, status 139" $S '^after the fault 139$'
expect "/dev/kmesg: the boot banner is in the kernel's message ring" $S '^HAMNIX MICRO 0\.[0-9]+ \(MILESTONE'
expect "/dev/kmesg: a board without a hardware random generator says at boot what its keys are made from" $S '^RANDOM: THIS BOARD HAS NO HARDWARE GENERATOR \(NO /DEV/RANDOM\): KEYS, SEQUENCE NUMBERS AND NONCES COME FROM THE CLOCK, THE PROCESS ID AND A SEED FILE\. FOR TESTS ONLY, NOT FOR A NETWORK$'
expect "/dev/kmesg: ... and the fault's report" $S "^\*\*\* HAMNIX MICRO: PROCESS [0-9]+ 'PTEST' ENDED: UNPRIVILEGED ACCESS VIOLATION AT 0X20000000"
expect "/dev/kmesg: a line written to it" $S '^KMESG-TEST-LINE$'
expect "trace: from the first instruction: the exec that started the command" $S '^[0-9]+ exec\(\.\.\., 0x[0-9a-f]+, 0x[0-9a-f]+\) = 0$'
expect "trace: hello's writes, as strace shows them, the data quoted" $S '^[0-9]+ write\(1, "traced", 6\) = 6$'
expect "trace: ... a newline as \\n, a long buffer cut with ..." $S '^[0-9]+ write\(1, "hello from a loaded prog"\.\.\., 28\) = 28$'
expect "trace: the command's exit status at the end (hello with one argument: 2)" $S '^[0-9]+ exits 2$'
expect "trace: ... a newline alone" $S '^[0-9]+ write\(1, "\\n", 1\) = 1$'
tl="$(grep -A2 -m1 '^trace-lines$' $S | tr '\n' ' ')"
set -- $tl
[ "${2:-0}" -gt 60 ] && [ "${3:-x}" = "$2" ] && ok "trace seq 1 60: $2 lines (more than the 1 KB ring holds: seq waited for the reader), none lost" || bad "trace seq 1 60: '$tl'"
expect "/proc/self/syscall: a process cannot trace itself" $S 'cat: cannot open /proc/self/syscall: a process cannot trace itself'
expect "/proc/N: syscall and mem listed" $S '^2$'
expect "/proc/self/mem: a global read back at its address" $S '^mem: own global read back$'
expect "/proc/self/mem: kernel RAM gives nothing" $S '^mem: kernel RAM refused$'
for l in "made, reads as zeros" "a system call takes the segment's bytes" "/proc/self/mem reads it" "/proc/blocks lists it" \
    "grown, contents kept, new bytes zero" "a vfork child shares it, its exec leaves it" "shrunk where it lies" \
    "more than 64 MB refused" "freed" "gone from /proc/blocks" \
        "placed where it can grow to its reach: 400 KB to 3 MB without moving"; do
    expect "second segment: $l" $S "^seg: $l\$"
done
expect "second segment: a freed one is not the process's any more (a fault, status 139)" $S '^segfree 139$'
for l in "3000000 bytes in 30 allocations" "every allocation holds what was written, the rest zeros" \
    "allocations outside the block, in pieces /proc/blocks lists" "a system call takes a piece's bytes" \
    "all freed: every piece went back to the kernel" "one allocation of 3000000 bytes, one piece" \
    "more than the arena holds is refused" "and the allocator goes on" \
    "ProgArenaFailed counted 1 refusal(s): the 60 MB (and what else was not given), no try"; do
    [ "$(grep -c "^chain: $l\$" $S)" = 2 ] && ok "heap in pieces: $l (alone, and with a child process behind the block)" || bad "heap in pieces: '$l' not printed twice"
done
expect "heap in pieces: with a child process behind it the block cannot grow, and the program takes its megabytes all the same" $S '^chain: the block cannot grow: the memory behind it is taken$'
expect "heap in pieces: both runs end with status 0" $S '^chain 0$'
expect "heap in pieces: ... (the one with the child behind the block)" $S '^wall 0$'
expect "heap in pieces: another process cannot read a process's piece: it is ended (139), the piece untouched" $S '^guard: another process reading the piece was ended \(139\); the piece is as it was$'
expect "heap in pieces: ... (status 0)" $S '^guard 0$'
grep -A2 '^leak: ending with 2 MB in a piece$' $S | grep -q '^pieces: 0 in /proc/blocks$' && ok "heap in pieces: a process that ends holding 2 MB in a piece: given back" || bad "heap in pieces: after a process ended with pieces: $(grep -A2 '^leak: ending' $S | tr '\n' ' ')"
expect "heap in pieces: 2 MB taken (the block's try to grow, then a piece): nothing counted in ProgArenaFailed" $S '^leak: ProgArenaFailed counted 0 refusal\(s\)$'
expect "/proc/meminfo: FileMax, the largest file in / (512 chunks of 4 KB here)" $S '^FileMax: +2048 kB$'
expect "a write past the largest file: the writer is told (EFBIG, once)" $S '^seq: write: file too large \(a file in / is at most the size /proc/meminfo calls FileMax\)$'
expect "... and the file holds exactly FileMax bytes" $S '^ *2097152$'
expect "shell: script file run by a second hamsh" $S '^script started$'
expect "shell: script: pipeline into a file" $S "^$NPROG $NPROG [0-9]+\$"
expect "shell: script: for loop" $S '^script word beta$'
expect "shell: script: arithmetic and if" $S '^script n is 42$'
expect "shell: script: built-in into a pipe" $S '^1 2 13$'
expect "shell: script: exit status" $S '^script status 5$'
expect "shell: Ctrl-C ends a looping foreground program (status 130)" $S '^interrupted 130$'
expect "shell: Ctrl-C ends a program that waits for console input" $S '^again 130$'
expect "shell: ls /sd shows the files of the FAT volume" $S '^PATTERN\.BIN$'
expect "shell: cat a file from the card" $S '^Hamnix Micro reads it with Hamnix fat\.ad\.$'
n40k="$(grep -c '^157 627 40000$' $S)"
[ "$n40k" = 2 ] && ok "shell: cp card -> tmpfs -> card, 40000 bytes each way" || bad "shell: the 40000-byte copies were counted $n40k times, expected 2"
expect "shell: a program run from the card" $S '^from the card 2$'
expect "shell: rm on the card" $S '^cat: cannot open /sd/BACK.BIN: .*file does not exist'
expect "shell: a program's output redirected to a new file on the card (cat F > /sd/G)" $S '^card-redir-out 0$'
expect "shell: ... and appended to it (>>)" $S '^card-redir-app 0$'
rl="$(sed -n 's/^card-redir-in 0 \([0-9]*\) \([0-9]*\)$/\1 \2/p' $S | head -1)"
[ -n "$rl" ] && [ "${rl% *}" = "$(( ${rl#* } + 1 ))" ] && ok "shell: a program's input redirected from a file on the card: the file has its lines and the appended one ($rl)" || bad "shell: wc -l < a file on the card: $(grep -a '^card-redir-in' $S | head -1)"
expect "shell: ... the file differs from the original only by the appended line (cmp: status 1)" $S '^card-redir-cmp 1$'
expect "shell: 40000 bytes through a redirection to the card arrive whole" $S '^card-redir-40k 0 40000$'
expect "shell: input from a file the card does not have is refused by name" $S '^hamsh: cannot open /sd/NONE.TXT for reading: .*file does not exist'
expect "card: forty long names looked up backwards, each found (fs/fat.ad goes round from the name found last)" $S '^fat-hint-back v39 v38 v37 (v[0-9]+ ){35}v1 v0 ?$'
expect "card: ... after an rm and a create, looked up here and there: the gone one not found, the new one found" $S '^fat-hint-mixed v0 v39 new v21 v19 v1 ?$'
# milestone 4
expect "shell: a background job is listed by jobs" $S '^\[1\]\+ Running ptest loop$'
expect "shell: ps (Hamnix's, reading /proc/tasks) shows the job as a process" $S '^ +[0-9]+ +[0-9]+ (ready|run) +4 proc +[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+ ptest$'
expect "shell: kill PID ends it (a note to /proc/PID/note); the shell reports the job done" $S '^\[1\]\+ Done ptest loop$'
[ "$(grep -c '^0$' $S)" = 2 ] && ok "shell: no ptest process is left, after the kill and after Ctrl-C on the pipeline" || bad "shell: expected two '0' counts of ptest in /proc/tasks, got $(grep -c '^0$' $S)"
expect "shell: > file 2>&1 keeps the two streams in order in one file" $S '^err two$'
[ "$(grep -c '^3 6 26$' $S)" = 2 ] && ok "shell: ... 26 bytes, nothing overwritten; and Tab completed /tmp/bo to /tmp/both" || bad "shell: '3 6 26' seen $(grep -c '^3 6 26$' $S) times, expected 2"
expect "shell: def and a call" $S '^hello world from a function$'
[ "$(grep -c '^history-probe$' $S)" = 2 ] && ok "shell: up-arrow recalls an earlier line" || bad "shell: history-probe seen $(grep -c '^history-probe$' $S) times, expected 2"
expect "shell: Tab completes a command name (ec -> echo)" $S '^completed-command$'
expect "shell: Ctrl-C ends a three-stage pipeline (status 130)" $S '^pipeline interrupted 130$'
expect "shell: a here-document typed at the prompt is the command's input" $S '^a here-document line$'
expect "shell: a here-document inside \$( ), typed at the prompt" $S '^got INSIDE \(THE\) BODY$'
expect "uptime: up, processes, idle share (no load average: there is none)" $S '^up [0-9]+ (sec|min), [0-9]+ processes, idle [0-9]+\.[0-9]%$'
expect "uptime: with the clock set, the time first" $S '^12:0[0-9]:[0-9][0-9] UTC up [0-9]+ (sec|min), [0-9]+ processes, idle [0-9]+\.[0-9]%$'
expect "uname" $S '^Hamnix Micro$'
expect "uname -a: name, release, board" $S '^Hamnix Micro 0\.[0-9]+ QEMU mps2-an[0-9]+$'
expect "which: a program" $S '^/bin/ls$'
expect "which: a built-in" $S '^cd: shell built-in$'
expect "which: a verb of the shell itself" $S '^exit: shell built-in$'
expect "which: a name that is nothing" $S '^which: nosuchcmd: not found$'
expect "which: ... status 1" $S '^which-status 1$'
expect "which: an empty name is not found" $S '^which-empty 1$'
expect "env lists the environment" $S '^PATH=/bin'
expect "printf: %s, %03d, %-3s, %x, %c" $S '^n=007\|ab \|ff z$'
expect "printf: the format again while arguments are left" $S '^one,two,three,$'
expect "basename PATH SUFFIX" $S '^my-file$'
expect "dirname" $S '^/tmp/some-dir$'
expect "history lists the typed lines, numbered" $S '^ +[0-9]+  echo history-mark-xyz$'
expect "clear: cursor home, erase the screen" $S '^1b 5b 48 1b 5b 32 4a$'
awk '$0=="mount-list"{on=1;next} $0=="mount-list-end"{on=0} on' $S | grep -qx "bind '#r' /bin" \
    && ok "mount alone lists the namespace" || bad "mount alone did not list bind '#r' /bin"
expect "cmp: the same: no output, status 0" $S '^cmp-same 0$'
expect "cmp: one file ends first" $S '^cmp: EOF on /tmp/n after byte 10$'
expect "cmp: the first byte that differs" $S '^/tmp/n /tmp/n3 differ: byte 9, line 5$'
expect "cmp -s: the status only" $S '^cmp-s 1$'
expect "cmp: a file that cannot be opened: status 2" $S '^cmp-missing 2$'
expect "shell: ... with status 0" $S '^heredoc 0$'
expect "shell: a redirection from a file that is not there: an error, the program is not started" $S '^hamsh: cannot open /no/such/file for reading: file does not exist$'
expect "shell: ... with status 1" $S '^no-input 1$'
expect "shell: seq, sort -r, head" $S '^5$'
expect "shell: sort | uniq -c" $S '^ *2 pear$'
expect "shell: tr" $S '^SHOUT$'
expect "shell: od" $S '^61 62 63 0a$'
expect "shell: cut" $S '^mid$'
expect "shell: tee into a file and a pipe" $S '^1 1 12$'
expect "shell: ... the file" $S '^through-tee$'
expect "shell: mv" $S '^moved-u$'
expect "shell: touch" $S '^touched$'
expect "shell: free (Hamnix's, reading /proc/meminfo): total, used, free" $S '^Mem: +[0-9]+ +[0-9]+ +[0-9]+$'
expect "shell: df (reading /proc/mounts): the card's size, used, free, use" $S '^sd0 +vfat +[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+% /sd$'
expect "shell: date before the clock is set says so and fails" $S '^date-unset 1$'
expect "shell: setdate, then date" $S '^2026-11-27 12:00:0[0-9] UTC$'
up="$(sed -n 's/^\([0-9]*\)\.[0-9]* \([0-9]*\)\.[0-9]*$/\1 \2/p' $S | tail -1)"
if [ -n "$up" ]; then set -- $up; [ "$2" -ge 2 ] && ok "shell: sleep 2 was spent idle (/proc/uptime: up $1 s, idle $2 s)" || bad "shell: idle time $2 s after sleep 2"; else bad "shell: no /proc/uptime line"; fi
expect "keyboard: a command typed key by key on the emulated matrix (Shift for capitals and _) ran" $S '^Typed On The Matrix 2026 x_y$'
expect "vi: left with :wq, status 0" $S '^vi-status 0$'
expect "vi: insert with a correction, dd, O" $S '^second limne$'
expect "vi: G \$ x x" $S '^thi$'
expect "vi: o" $S '^appended via o$'
[ "$(grep -c '^4 7 36$' $S)" = 2 ] && ok "vi: the file is 4 lines, 36 bytes; an edit abandoned with :q! left it alone" || bad "vi: '4 7 36' seen $(grep -c '^4 7 36$' $S) times, expected 2"
grep -aq 'E: no write since last change (:q! overrides)' $B/shell.out && ok "vi: :q with unsaved changes is refused (its status line says so)" || bad "vi: no refusal of :q with unsaved changes"
wk="$(sed -n 's/^  processor wake-ups from sleep: *\([0-9]*\)\.[0-9]* per second.*/\1/p' $S | tr '\n' ' ')"
set -- $wk
if [ $# = 2 ]; then
    echo "[test] info: idle at the shell: $1 processor wake-ups per second with tickless idle, $2 with the periodic tick"
    [ "$1" -le 20 ] && ok "shell: idle with tickless idle: $1 wake-ups per second (20 or fewer)" || bad "shell: $1 wake-ups per second with tickless idle"
    [ "$2" -ge 900 ] && ok "shell: the same with the periodic tick: $2 per second" || bad "shell: $2 wake-ups per second with the periodic tick, expected about 1000"
else
    bad "shell: idlestat printed '$wk'"
fi
expect "shell: idlestat: fewer than 100 tick interrupts a second while idle, the display's refreshes included (1000 with the periodic tick)" $S '^  tick interrupts taken: +[0-9]{1,2}\.[0-9] per second'
expect "shell: suspend, ended by a key after about 1.5 s" $S '^woke: console after 1[0-9][0-9][0-9] ms, processor woken [0-9]+ times in all suspends$'
expect "shell: suspend 2 -n, ended by its timer after 2000 ms" $S '^woke: timer after 2000 ms, processor woken [0-9]+ times in all suspends$'
[ "$(grep -c '^persistent-history-probe$' $S)" = 2 ] && ok "shell: history survives exit: the next shell recalls a line of the previous one" || bad "shell: persistent-history-probe seen $(grep -c '^persistent-history-probe$' $S) times, expected 2"
expect "shell: a pasted block of 60 command lines (2 KB in one write): every line ran, in order" $S '^60 180 900$'
grep -q '^60 180 900$' $S || { echo "[test]   /proc/console after the paste:"; tac $S | sed -n '/^mux_frames_out:/,/^mode:/p' | tac | sed 's/^/[test]     /'; grep -a '^console: input thrown away' $S | sed 's/^/[test]   at the end: /'; }
[ "$(grep -c '^hist-03$' $S)" = 2 ] && [ "$(grep -c '^hist-02$' $S)" = 1 ] && [ "$(grep -c '^hist-12$' $S)" = 1 ] \
    && ok "shell: history: twelve commands typed, ten Up keys recall the tenth-previous (echo hist-03), Enter runs it again" \
    || bad "shell: history: ten Up keys did not recall the tenth-previous command (hist-03 printed $(grep -c '^hist-03$' $S) times)"
# milestone 5: namespaces
expect "ns: the shell's namespace is the boot namespace (ten binds: /net since the LAN9118, 2026-12-04, /mnt/plumb since 2026-12-08, the card's /home since 2026-12-11)" $S '^10 30 168$'
expect "ns: a bind made inside \`ns { }\` (a child after rfork RFNAMEG) works there: file read, eleven binds" $S '^11 33 193$'
expect "ns: ... and is invisible to the parent" $S '^cat: cannot open /tmp/un/afile: .*file does not exist'
[ "$(grep -c '^10 30 168$' $S)" = 2 ] && ok "ns: the parent's namespace is unchanged after the block" || bad "ns: '10 30 168' seen $(grep -c '^10 30 168$' $S) times, expected 2"
expect "union: a name both directories have comes from the first" $S '^from-a$'
expect "union: a name only the second has is found there" $S '^only-b$'
expect "union: the listing is both directories' names, each once (shared, afile, bfile)" $S '^3 3 19$'
expect "union: a new name is refused when no member was bound with -c (Plan 9), and the shell says why" $S '^echo: redirect: cannot open output file: mounted directory forbids creation \(union has no -c member\)$'
expect "union: ... and no member got the file" $S '^2 2 13$'
expect "union: with a -bc member a new file goes to that one" $S '^cfile$'
expect "ns: /proc/self/ns lists the union in bind order with its flags" $S "^bind -bc '#t/tmp/uc' /tmp/un\$"
expect "ns: replay: the script ran" $S '^replay-status 0$'
sed -n '/^saved-ns-follows$/,/^replayed-ns-follows$/p' $S | grep '^bind\|^mount' > $B/ns.saved
sed -n '/^replayed-ns-follows$/,/^ns-texts-end$/p' $S | grep '^bind\|^mount' > $B/ns.replayed
[ "$(grep -c . $B/ns.saved)" = 13 ] && cmp -s $B/ns.saved $B/ns.replayed && ok "ns: the 13 lines of /proc/self/ns, run in an empty namespace (\`ns clean\`), build a namespace that prints the same 13 lines" \
    || bad "ns: replay differs: $(grep -c . $B/ns.saved) lines saved, $(grep -c . $B/ns.replayed) replayed"
grep -q '^3 11 82$' $S && grep -q '^4 14 109$' $S && ok "ns: /proc/PID/ns of a job started before a bind has 3 lines naming /tmp, the shell's own has 4" || bad "ns: the job's and the shell's /proc/<pid>/ns do not differ as expected"
expect "ns: unmount removes the union" $S '^cat: cannot open /tmp/un/shared: .*file does not exist'
expect "ns: bind -b over /bin replaces a program inside the block (seq is /bin/hello there)" $S '^  arg: 7$'
expect "ns: ... and only there" $S '^7$'
expect "ns: a template made with \`ns clean\`, entered: the root is /tmp/ua plus the mount points /bin and /fd" $S '^4 4 20$'
expect "ns: ... and nothing else is reachable in it" $S '^cat: cannot open /tmp/copy: .*file does not exist'
expect "ns: \`with bind\` binds for the block" $S '^ONLY-B$'
expect "ns: ... and unbinds at its end" $S '^cat: cannot open /tmp/un/bfile: .*file does not exist'
expect "ns: bind of a source that does not exist fails with the kernel's error string" $S '^bind: bind failed: source does not resolve in this namespace$'
# milestone 5: drivers as files
expect "devices: the script ran to its end" $S '^devices-script 0$'
expect "devices: cat /dev/sht4x/temperature (the model set to 25 C with echo)" $S '^24\.998$'
expect "devices: cat /dev/sht4x/humidity" $S '^56\.500$'
expect "devices: a negative temperature" $S '^-34\.063$'
expect "devices: ... and humidity" $S '^-4\.047$'
expect "devices: the sensor's serial number" $S '^0f3a9b2c$'
expect "devices: the same sensor through /dev/i2c/0/ctl: write 89, read 6 bytes" $S '^0f 3a 06 9b 2c 2d$'
expect "devices: an I2C address without a device" $S '^nack$'
[ "$(grep -c '^H$' $S)" = 3 ] && [ "$(grep -c '^L$' $S)" = 1 ] && ok "devices: /dev/gpio/2 driven 1, 0, 1 in a loop reads H, L, H at the pin wired to it; a pin driven from outside reads H" \
    || bad "devices: gpio levels: $(grep -c '^H$' $S) H and $(grep -c '^L$' $S) L, expected 3 and 1"
expect "devices: the model shows pin 2 as an output at 1" $S '^2 out 1$'
expect "devices: /dev/screen/ctl" $S '^size 800 480 depth 1 text 100 30 refreshes [0-9]+$'
expect "devices: /dev/power/ctl switches tickless idle off" $S '^tickless: +0$'
expect "devices: ls /dev/sht4x" $S '^temperature$'
expect "devices: text written to /dev/screen/text is on the screen (read back from /dev/screen/text)" $S '^Shown-On-Panel$'
expect "devices: /dev/screen/data is the frame buffer, 48000 bytes" $S '^[0-9]+ [0-9]+ 48000$'
expect "devices: text written to /dev/keys is typed on the emulated key matrix and runs as a command" $S '^Typed-Via-Dev-Keys$'
expect "devices: ls /dev: console, null, zero, user, hostowner, ticks, time, timezone, consctl, kmesg, eia1, eia2, flash, flashctl, wctl and twelve driver directories and files (user and hostowner since 2026-12-12, users and permissions; time and timezone since 2026-12-12, plumb and wctl since 2026-12-08, mux since milestone 8, gpioev since the robot files, sd since the card's export for USB, net since the LAN9118, kmesg since 2026-12-04, eia2, the modem's line, since 2026-12-14)" $S '^27 27 [0-9]+$'
expect "help: /bin/help names the namespace commands" $S '^  namespace +bind \[-b\|-a\|-c\] SRC NAME +unmount NAME'
expect "help: ... 9P and the device files" $S '^  9P +exportfs -s N DIR & +mount /srv/N NAME'
# milestone 5: 9P
after() { grep -A"$2" -m1 "^$1\$" $S | tail -n +2 | tr '\n' ' '; }   # the $2 lines after the first line $1
seq_is() { [ "$(after "$1" "$2")" = "$3" ] && ok "$4" || bad "$4 (got '$(after "$1" "$2")')"; }
expect "9p: Hamnix's p9srv_demo posts itself in /srv" $S '^demo$'
expect "9p: mount /srv/demo /n/demo; cat /n/demo/hello (Twalk, Topen, Tread through the kernel's client)" $S '^p9demo says hi$'
expect "9p: /proc/self/ns shows the mount as a command" $S '^mount /srv/demo /n/demo$'
expect "9p: unmount: the name is gone" $S '^cat: cannot open /n/demo/hello: .*file does not exist'
expect "9p: mounted again under a label" $S '^P9DEMO SAYS HI$'
expect "9p: ... which /proc/self/ns shows" $S '^mount /srv/demo /n/d2 as dlabel$'
seq_is p9-list 2 "a sub " "9p: exportfs -s ex /tmp/ex, mounted: ls /n/ex lists the server's directory (a, sub)"
expect "9p: a file read through the mount" $S '^exported-one$'
expect "9p: ... and one in a subdirectory (a two-name walk)" $S '^exported-deep$'
seq_is p9-new 2 "through-the-mount appended " "9p: a file created through the mount (Tcreate, Twrite), then appended to, is in the server's directory"
seq_is p9-five 1 "9 9 18 " "9p: a program's output redirected onto the mount with > and >>, read back with <"
seq_is p9-errs 1 "ls: /nonexistent: no such file or directory " "9p: > file 2>&1 onto the mount"
expect "9p: a program copied to the mount runs from it" $S '^  arg: ran-from-9p$'
seq_is p9-after 6 "errs five hello made renamed sub " "9p: mkdir, rm and mv through the mount"
expect "9p: a name the server does not have" $S '^cat: cannot open /n/ex/gone: .*file does not exist'
seq_is p9-union 3 "7 7 39 local-file exported-deep " "9p: mount -a adds the server after a local directory: one listing, files of both"
expect "9p: ... /proc/self/ns shows the flag" $S '^mount -a /srv/ex /tmp/u9$'
seq_is p9rule-a 4 "own other mine bind -a '#t/tmp/pv' /tmp/pu " "union: bind -a at a directory nothing is bound at: its own files first, then the bound directory's; /proc/self/ns shows the one bind"
seq_is p9rule-b 4 "other own theirs own " "union: bind -b there: the bound directory first; unmount restores the directory"
seq_is p9rule-c 2 "own viac " "union: bind -ac there: a create goes to the member bound with -c"
seq_is p9rule-n 4 "theirs more mkdir: cannot create directory /tmp/pu/d: mounted directory forbids creation (union has no -c member) 3 3 18 " "union: bind -a at a directory: the directory is no -c member (Plan 9): touch and mkdir of a new name are refused with the reason, >> to a member's file is written there"
seq_is p9rule-s 2 "here 3 3 18 " "union: bind -c DIR DIR, then bind -a B DIR: a create goes to DIR itself"
seq_is p9rule-m 4 "7 7 37 mine exported-deep own " "9p: mount -a at a directory nothing is bound at: the directory first, then the server; unmount restores the directory"
expect "9p: a mount made inside ns { } works there" $S '^EXPORTED-DEEP$'
expect "9p: ... and is not in the shell's namespace" $S '^cat: cannot open /n/inner/sub/d: .*file does not exist'
expect "9p: the server killed while mounted: an error, not a hang" $S '^cat: cannot open /n/ex/sub/d: .*(the server has gone|file does not exist)'
seq_is p9-srv-empty 1 "p9-srv-end " "9p: rm /srv/NAME removes a posted server: /srv is empty"
seq_is p9-jobs 1 "p9-jobs-end " "9p: exportfs ends by itself when its mount and its /srv name are gone; no job is left"
seq_is p9-ps 1 "p9-ps-end " "9p: ... and no exportfs process"
seq_is p9-pc 4 "readme sub a file on the PC pc-deep " "9p serial: srv /dev/eia1 pc; mount /srv/pc /n/pc: the PC's directory (tools/hm9pd.py on the second UART) listed and read"
[ "$(tr '\n' ' ' < $PCDIR/from-device 2>/dev/null)" = "made-on-the-device 1 2 3 " ] && ok "9p serial: a file created and appended to on the device is on the PC" || bad "9p serial: $PCDIR/from-device is '$(cat $PCDIR/from-device 2>&1)'"
[ -d $PCDIR/newdir ] && [ ! -e $PCDIR/readme ] && ok "9p serial: mkdir and rm reached the PC's directory" || bad "9p serial: mkdir/rm did not reach $PCDIR"
cmp -s $PCDIR/hello $B/user/hello && ok "9p serial: cp /bin/hello to the PC: byte-identical there ($(stat -c %s $PCDIR/hello) bytes)" || bad "9p serial: the copied program differs"
expect "9p serial: ... and it runs from the PC's directory" $S '^  arg: ran-from-the-pc$'
expect "9p serial: /proc/self/ns shows the mount" $S '^mount /srv/pc /n/pc$'
expect "9p serial: unmount" $S '^cat: cannot open /n/pc/sub/d: .*file does not exist'
expect "9p serial: mounted again (a new Tversion on the same line)" $S '^PC-DEEP$'
expect "9p serial: with nobody at the other end the mount fails after its 5 s, it does not hang" $S '^mount: .*(server has gone|9P)'
# threads in a process, 9P with many requests at once
nt="$(grep -c '^thr ok: ' $S)"
[ "$nt" = 21 ] && grep -q '^thr: all checks passed$' $S && ok "threads: thrtest: all $nt checks (three threads and a qlock, a qlock handed over, a bounded buffer on semaphores, tsemacquire's timeout, threadint, shared descriptors and directory, the last thread's exit code, exit(7), a fault and a guard hit ending the process, a note with a handler and one without, exec refused, /proc/N/threads, a brk under a child of rfork, memory in use not given back, an argument's NUL written over during spawn, rfork with no room on a thread's stack, a wait of nearly 2^64 ms)" || bad "threads: $nt of 21 checks of thrtest passed"
grep '^thr FAIL' $S
expect "threads: a thread shares the process's second segment and grows it" $S '^thr seg: a thread shares the second segment and grows it$'
grep '^thr bench' $S | sed 's/^/[test] info: /'
np="$(grep -c '^p9 ok: ' $S)"
[ "$np" = 9 ] && grep -q '^p9: all checks passed$' $S && ok "9p: p9test: all $np checks (a read the server answers late holds up nobody, Tflush, three reads waiting at once beside a fourth request, six servers mounted, all of them ending)" || bad "9p: $np of 9 checks of p9test passed"
grep '^p9 FAIL\|^p9 info' $S
# milestone 6: notes
nn="$(grep -c '^note ok: ' $S)"
[ "$nn" = 18 ] && grep -q '^notes: all passed$' $S && ok "notes: notetest: all $nn checks (a handler in a computing and in a sleeping process, with and without a floating-point context, the default action, kill, noted(1), three in a row, ctl stop/start/kill; milestone 8: a process blocked in a pipe read, in waitpid, in a 9P request, in a console read; a note during a handler; d8-d15 across a handler; no room on the stack)" || bad "notes: $nn of 18 checks of notetest passed"
expect "notes: ... the console case ran by itself and passed" $S '^cons-status 0$'
grep '^note FAIL' $S
expect "notes: Ctrl-C reaches a foreground program's handler as the note \"interrupt\"" $S "^notetest: note 'interrupt'\$"
expect "notes: ... and the program goes on and ends by itself (42, not 130)" $S '^caught-status 42$'
expect "notes: echo TEXT > /proc/PID/note from the unmodified shell reaches the handler" $S "^notetest: note 'from-the-shell'\$"
nd="$(grep -cE '^\[[0-9]+\][+-]? +Done notetest catch$' $S)"
[ "$nd" = 2 ] && ok "notes: the job with the handler ends by itself after its note; echo kill > /proc/PID/note ends a stopped one that has a handler (2 jobs done)" || bad "notes: $nd of 2 'notetest catch' jobs reported done"
expect "ctl: echo stop > /proc/PID/ctl: ps shows the process stopped" $S '^ +[0-9]+ +[0-9]+ stop +[0-9]+ proc .* notetest$'
expect "ctl: /proc/PID lists note, ctl and ns" $S '^ctl$'
# milestone 6: services
expect "svc: svc start NAME (Hamnix's supervisor in the shell, /etc/services.d/NAME.svc): svc status shows it running" $S '^tick  state=running  ns=init  pid=[0-9]+  restart=on-failure  restarts=0  uptime=[0-9]+s  exec=/bin/sleep 100$'
seq_is svc-list 3 "ctl tick tick  state=running  ns=init  pid=$(sed -n 's/^tick  state=running  ns=init  pid=\([0-9]*\) .*/\1/p' $S | head -1)  restart=on-failure  restarts=0  uptime=0s  exec=/bin/sleep 100 " "svc: the kernel's copy (svc_publish): ls /proc/svc lists ctl and the service, cat /proc/svc/tick is the same line"
seq_is svc-stopped 1 "tick  state=stopped  ns=init  pid=0  restart=on-failure  restarts=0  exec=/bin/sleep 100 " "svc: echo \"stop tick\" > /proc/svc/ctl: the supervisor takes the request from its mailbox (svc_ctl) and stops the service"
expect "svc: restart: always: a service that ends is started again" $S '^again  state=(running|restarting)  ns=init  pid=[0-9]+  restart=always  restarts=[1-9]'
nsaid="$(grep -A1 -m1 'grep -c said' $S >/dev/null; sed -n '/^svc-end$/q;p' $S | grep -E '^[0-9]+$' | tail -1)"
[ "${nsaid:-0}" -ge 2 ] && ok "svc: its output is in /var/log/svc/again.log, once per start ($nsaid lines)" || bad "svc: /var/log/svc/again.log has '${nsaid}' lines of the service's output"
[ "$(after svc-end 2 | grep -o 'state=stopped' | wc -l)" = 2 ] && ok "svc: svc stop: both services stopped, as svc status shows" || bad "svc: after svc stop: $(after svc-end 2)"
# runlevels
seq_is rl-start 2 "runlevel 3 runlevel 3 " "runlevels: the boot shell entered the default runlevel 3 (no /etc/runlevel): runlevel and init say so"
[ "$(grep -c '^\[init\] entering runlevel' $S)" = 4 ] && ok "runlevels: '[init] entering runlevel N' is printed by init N only (4 times in the session), not by the entry at boot" || bad "runlevels: $(grep -c '^\[init\] entering runlevel' $S) '[init] entering runlevel' lines, 4 expected"
seq_is rl-4 2 "[init] entering runlevel 4 rc4-ran " "runlevels: init 4: /etc/rc.d/rc.4 is run; its own 'init 5' does nothing (the guard)"
after rl-4-status 3 | grep -Eq '^runlevel 4 lv4  state=running  ns=init  pid=[0-9]+  restart=on-failure  restarts=0  uptime=[0-9]+s  exec=/bin/sleep 300 bad  state=(restarting|running)  ns=init  pid=[0-9]+  restart=on-failure  restarts=[2-9]  ' \
    && ok "runlevels: level 4: its enabled service runs; one that fails at once was tried again 2 to 9 times in 3 s (200 ms, doubling to 800 ms), not in a loop" || bad "runlevels: level 4: $(after rl-4-status 3)"
after rl-3-status 3 | grep -Eq '^lv4  state=stopped .* bad  state=stopped .* tick  state=stopped ' && ok "runlevels: init 3: the services of level 4 are stopped (the failing one too: no more tries)" || bad "runlevels: after init 3: $(after rl-3-status 3)"
seq_is rl-enable 5 "name: tick ns: init exec: /bin/sleep 100 restart: on-failure enabled: yes " "runlevels: svc enable NAME writes 'enabled: yes' into its definition, the other lines kept"
seq_is rl-disable 1 "enabled: no " "runlevels: svc disable NAME: one 'enabled:' line, 'no'"
after rl-range 3 | grep -q '^init: the runlevel is 0..6 .*telinit: the runlevel is 0..6 .*runlevel 3 $' && ok "runlevels: init 7 and telinit x are refused, the level stays" || bad "runlevels: init 7: $(after rl-range 3)"
[ "$(after rl-max 2 | awk '{print $NF}')" = 32 ] && grep -q 'svc: table full$' $S \
    && ok "runlevels: 34 more definitions: the supervisor keeps 32 services (SVC_MAX) and says 'table full' for one more" || bad "runlevels: SVC_MAX: $(after rl-max 5)"
after rl-boot 2 | grep -Eq '^runlevel 4 lv4  state=running ' && ok "runlevels: echo 4 > /etc/runlevel: the next boot shell entered runlevel 4 by itself and started its service" || bad "runlevels: after the new shell: $(after rl-boot 2)"
# the next boot shell takes over the services the last one left running
tob="$(after to-before 2)"; toa="$(after to-after 2)"
kp=$(echo "$tob" | sed -n 's/^keep  state=running  ns=init  pid=\([0-9]*\) .*/\1/p'); gp=$(echo "$tob" | sed -n 's/.* gone  state=running  ns=init  pid=\([0-9]*\) .*/\1/p')
kp2=$(echo "$toa" | sed -n 's/^keep  state=running  ns=init  pid=\([0-9]*\) .*/\1/p'); gp2=$(echo "$toa" | sed -n 's/.* gone  state=running  ns=init  pid=\([0-9]*\) .*/\1/p')
tops="$(sed -n '/^to-after$/,/^to-ps-end$/p' $S)"
kpp=$(echo "$tops" | awk -v p="$kp" '$1==p && $NF=="sleep" {print $2}')
kpn=$(echo "$tops" | awk -v p="$kpp" '$1==p {print $NF}')
nsl=$(echo "$tops" | awk '$NF=="sleep"' | wc -l)
[ -n "$kp" ] && [ "$kp" = "$kp2" ] && [ "$kpn" = hamsh ] && echo "$toa" | grep -q '^keep  state=running .* restarts=0 ' \
    && ok "services: the next boot shell took over a service the last one left running: the same process ($kp), now its child (parent $kpp, a hamsh), restarts 0" \
    || bad "services: take-over: before '$tob' after '$toa' parent '$kpp' ($kpn)"
[ -n "$gp" ] && [ -n "$gp2" ] && [ "$gp" != "$gp2" ] && [ "$nsl" = 3 ] \
    && ok "services: one that ended meanwhile was started again ($gp -> $gp2); three sleeps run (lv4, keep, gone): none twice" \
    || bad "services: the ended one: before '$gp' after '$gp2', $nsl sleep processes (3 expected): $tops"
after rl-boot-3 2 | grep -Eq '^runlevel 3 lv4  state=stopped ' && ok "runlevels: ... and init 3 from there stops it" || bad "runlevels: $(after rl-boot-3 2)"
seq_is p9-replayed 1 "exported-one " "ns: a namespace text with a mount line, replayed in ns clean { } by a second shell: the file behind the mount is read there"
nsm="$(sed -n '/^p9-ns-saved$/,/^p9-ns-saved-end$/p' $S | grep -v '^p9-ns')"; nsr="$(sed -n '/^p9-ns-replayed$/,/^p9-ns-replayed-end$/p' $S | grep -v '^p9-ns')"
[ -n "$nsm" ] && [ "$nsm" = "$nsr" ] && echo "$nsm" | grep -q '^mount /srv/ex /n/ex$' && ok "ns: ... and its /proc/self/ns is the same $(echo "$nsm" | grep -c .) lines, the mount among them" || bad "ns: replayed namespace differs: saved '$nsm' replayed '$nsr'"
# milestone 6: 9P under several users and under Ctrl-C
BIG="$(seq 11000 | wc | tr -s ' ' | sed 's/^ //')"
seq_is p9-four 4 "$BIG $BIG $BIG $BIG " "9p: four processes read one 59 KB file through one mount at the same moment: each gets all of it"
seq_is p9-two 2 "$(seq 3000 | wc | tr -s ' ' | sed 's/^ //') $(seq 4000 | wc | tr -s ' ' | sed 's/^ //') " "9p: two processes write through one mount at the same moment: both files complete on the server"
expect "9p serial: Ctrl-C ends a program that waits for a server that does not answer" $S '^p9-int 130$'
expect "9p serial: ... and a second user of the mount, held up by the same request" $S '^p9-int2 130$'
seq_is p9-recovered 2 "pc-deep a file on the PC " "9p serial: when the server answers at last the old reply is read away and the mount works (the connection was not given up)"
# the same session as the fake e-paper panel showed it
P=$B/panel-shell.txt
python3 -I tests/display/panel2png.py $B/panel-shell.bin $B/panel-shell --font third_party/font8x8/font8x8_basic.h --yscale 2 --keep 3 > $P 2>&1; prc=$?
grep '^records:\|^image:' $P
awk '/^text:$/{f=1; next} f' $P | grep -v '^$' | tail -8 | sed 's/^/    | /'
[ $prc -eq 0 ] && ok "display: the session's panel stream is well-formed" || bad "display: panel2png.py failed on the session's stream ($prc)"
nfull="$(sed -n 's/^records: full \([0-9]*\) partial \([0-9]*\).*/\1/p' $P)"; npart="$(sed -n 's/^records: full \([0-9]*\) partial \([0-9]*\).*/\2/p' $P)"
# (how many of each depends on how the session's output falls into the
# display thread's flushes, which is host timing: 2 to 4 partial ones seen
# on an idle PC, none at all on a busy one, where every flush found the
# screen scrolled; the `printf a ; sleep 3 ; printf b` above is one partial
# refresh on any PC)
[ "${npart:-0}" -ge 1 ] && [ "${nfull:-0}" -ge 2 ] && ok "display: the console reached the panel in $nfull full and $npart partial refreshes" || bad "display: $nfull full and $npart partial refreshes"
awk '/^text:$/{f=1; next} f' $P | grep -q '^60 180 900$' && awk '/^text:$/{f=1; next} f' $P | grep -q '^hamsh\$ halt 0$' \
    && ok "display: the last frame, read back from its pixels, shows the end of the session (the paste count, 'hamsh\$ halt 0')" \
    || bad "display: the last frame does not show the end of the session"
nmark="$(grep -c '^0 0 0$' $S)"
[ "$nmark" = "$m" ] && ok "shell: all $m commands were answered" || bad "shell: $nmark of $m commands answered"

# A shell started from the shell is a nested shell (handbook 8.6a): only a
# prompt, the parent's environment, history and window, a namespace of its
# own, Ctrl-C to what is in front, exit and Ctrl-D with the status, as deep
# as memory allows.  Waits for what the device prints, in counted
# instructions.
echo "[test] --- 8b. a shell inside the shell (tests/shell/subshell_test.py)"
python3 -I tests/shell/subshell_test.py --elf $B/hmicro.elf --machine $MACHINE --img $B/sd.img --out $B/subshell > $B/subshell.txt 2>&1; sbrc=$?
cat $B/subshell.txt
nsb="$(grep -c '^\[subshell\] ok: ' $B/subshell.txt)"
[ $sbrc -eq 0 ] && [ "$nsb" = 30 ] && ok "nested shells: $nsb checks" || bad "nested shells: status $sbrc, $nsb of 30 checks ok"
# The command line as a demanding Linux user meets it: the cases of
# tests/shell/cli_cases.txt typed at the prompt, their output and status
# compared (the QA pass of 2026-12-15; handbook 8.6e).
echo "[test] --- 8c. the command line, case by case (tests/shell/cli_check.py, cli_cases.txt)"
python3 -I tests/shell/cli_check.py --elf $B/hmicro.elf --machine $MACHINE --img $B/sd.img > $B/cli.txt 2>&1; clrc=$?
grep -v '^\[cli\] ok: ' $B/cli.txt
ncl="$(grep -c '^\$ ' tests/shell/cli_cases.txt)"
[ $clrc -eq 0 ] && grep -q '^\[cli\] ok: all ' $B/cli.txt && ok "command line: $(sed -n 's/^\[cli\] ok: all //p' $B/cli.txt) commands and waits of cli_cases.txt ($ncl command lines) answered as written" || bad "command line: $(grep -c '^\[cli\] FAIL' $B/cli.txt) cases failed ($B/cli.txt)"
fi
if want 9; then
echo "[test] === 9. 9P from the host: the device's own tree exported over its console line (tests/9p/host_test.py, tools/hm9p.py)"
# The host side is a 9P2000 client written with the Python standard library
# only.  It types \`exportfs /dev/console\` at the shell, speaks 9P on the
# emulated UART (QEMU's stdio here), and ends the session with four zero
# bytes; every check is a line of its output.
python3 -I tests/9p/host_test.py --cmd "setpriv --pdeathsig TERM $QEMU $QFLAGS $SDCARD -kernel $B/hmicro.elf" $B/user/hello --halt > $B/9p-host.txt 2>&1; hrc=$?
cat $B/9p-host.txt
nh="$(grep -c '^\[9p-host\] ok: ' $B/9p-host.txt)"
[ $hrc -eq 0 ] && [ "$nh" = 34 ] && ok "9p: host client against exportfs on the console: $nh checks (authentication with an ed25519 key among them)" || bad "9p: host client: status $hrc, $nh of 34 checks ok"
echo "[test] --- 9a. the device's files on the PC in one line: hm9p.py finds the port; hm9p.py mount DIR (FUSE, no root); whose namespace (tests/9p/pcmount_test.py)"
python3 -I tests/9p/pcmount_test.py "setpriv --pdeathsig TERM $QEMU $QFLAGS $SDCARD -kernel $B/hmicro.elf" $B/user/hello $B/pcmount > $B/pcmount.txt 2>&1; prc=$?
cat $B/pcmount.txt
np="$(grep -c '^\[pcmount\] ok: ' $B/pcmount.txt)"
if grep -q '^\[pcmount\] skipped: ' $B/pcmount.txt; then
    [ $prc -eq 0 ] && [ "$np" = 5 ] && ok "9p: the PC's side: $np checks; $(grep '^\[pcmount\] skipped: ' $B/pcmount.txt | sed 's/^\[pcmount\] //')" || bad "9p: the PC's side: status $prc, $np of 5 checks ok (no FUSE on this PC)"
else
    [ $prc -eq 0 ] && [ "$np" = 19 ] && ok "9p: the PC's side: $np checks (the device's tree mounted with FUSE and used with the PC's programs among them)" || bad "9p: the PC's side: status $prc, $np of 19 checks ok"
fi

echo "[test] === 9b. the console line shared: a terminal, 9P served by the device and 9P served by the host at once (tests/9p/mux_test.py, tools/hmterm.py)"
# The console UART on a Unix socket this time, so that one host program
# can leave (or be killed) and the next can connect.  Milestone 8.
MW=$B/muxtest; mkdir -p $MW; rm -f $MW/con.sock
setpriv --pdeathsig TERM timeout 900 "$QEMU" -M $MACHINE -nographic -monitor none -serial unix:$MW/con.sock,server=on,wait=off -no-reboot $SDCARD -kernel $B/hmicro.elf </dev/null >$MW/qemu.log 2>&1 &
MQ=$!
python3 -I tests/9p/mux_test.py --unix $MW/con.sock $B/user $MW --halt > $B/mux.txt 2>&1; mrc=$?
kill $MQ 2>/dev/null; wait $MQ 2>/dev/null
cat $B/mux.txt
nm="$(grep -c '^\[mux\] ok: ' $B/mux.txt)"
[ $mrc -eq 0 ] && [ "$nm" = 33 ] && ok "mux: the shared console line: $nm checks" || bad "mux: the shared console line: status $mrc, $nm of 33 checks ok"

echo "[test] === 9c. 9P across machines over TCP, encrypted (hamnix-9ps v1): network mounts and cpu; 9P through ssh (tests/9p/net9p_test.py, tests/9p/sec_pc_test.py, tools/hm9pd.py, tools/hmcpu.py, tools/hm9p.py, tools/hm9psec.py)"
# The PC's half of the encryption alone (tools/hm9psec.py and the tools that
# use it; no emulator): the known answers, an exchange, what a receiver must
# refuse, the server's key kept, changed and given, authentication v2, each
# "no way down" case, no `cryptography` package.  Once, not per board.
if [ "$MACHINE" = mps2-an500 ]; then
python3 -I tests/9p/sec_pc_test.py $B/sec-pc > $B/sec-pc.txt 2>&1; src=$?
cat $B/sec-pc.txt
nsec="$(grep -c '^\[sec\] ok: ' $B/sec-pc.txt)"
[ $src -eq 0 ] && [ "$nsec" = 40 ] && ok "encryption, the PC's half: $nsec checks" || bad "encryption, the PC's half: status $src, $nsec of 40 checks ok"
fi
# The board's LAN9118 on QEMU's user-mode network (no root: the PC's
# 127.0.0.1 is 192.168.7.1 to the device); netd, raw streams, the kernel's
# 9P client over TCP, fauth, cpu -R with the PC's tree at /mnt/term.
# Encrypted since 2026-12-12 (docs/9p.md, "Encryption between machines"):
# the server's key kept, changed and given; no way down, both ways; records
# netd must refuse; authentication v2; and the machine's frames, captured by
# QEMU, searched for what was sent encrypted.
python3 -I tests/9p/net9p_test.py --qemu "setpriv --pdeathsig TERM $QEMU $QFLAGS -kernel $B/hmicro.elf" $B $B/net9p > $B/net9p.txt 2>&1; nrc=$?
cat $B/net9p.txt
nn="$(grep -c '^\[net9p\] ok: ' $B/net9p.txt)"
# (an image with /bin/ssh, the Cortex-M7 board's: an ssh session, 6 checks,
# and 9P through ssh, tools/hm9p.py --ssh, 6 checks, when this PC has ssh;
# a key that logs in as the user none over 9P and cpu, 9 checks, over ssh 3 more)
wn=70; [ -e $B/user/ssh ] && command -v ssh >/dev/null && wn=96
# (... and the device's ssh client against this PC's sshd, run without root: 3 more)
[ $wn = 96 ] && { command -v sshd >/dev/null || [ -x /usr/sbin/sshd ]; } && command -v ssh-keygen >/dev/null && wn=99
[ $nrc -eq 0 ] && [ "$nn" = $wn ] && ok "net9p: network mounts and cpu over TCP: $nn checks" || bad "net9p: network mounts and cpu over TCP: status $nrc, $nn of $wn checks ok"
fi
if want 10; then
echo "[test] === 10. out of memory: / filled until the kernel refuses, a burst of background jobs; the session goes on"
# Files in / take their data from the kernel heap, which is also where a new
# process gets its kernel stack.  mm/slab.ad keeps a reserve that file data
# may not take; this session fills / until writes are refused and then
# shows that a command still starts, that rm gives the memory back, and that
# more background jobs than there are process slots are refused one by one.
# The end mark of a command is a built-in here (`echo`), not a program.
qemu_start $B/hmicro.elf $B/mem.out "$SDCARD"
e=0
# (the typed line is one line of the raw log, with the shell's redraws; the
# built-in's output is the second line that holds the mark)
she() { e=$((e+1)); say "$1\\r"; say "echo she-$e-done\\r"; wait_for "she-$e-done" 2 || { bad "memory: no answer to command #$e ($1)"; return 1; }; }
if wait_for "hamsh\$ " && wait_for "ed-readline-first"; then
    she 'cat /proc/meminfo'
    she 'seq 1 200000 > /tmp/a'
    she 'cp /tmp/a /tmp/b'
    she 'cp /tmp/a /tmp/c'
    she 'seq 1 5000 > /tmp/d'
    she 'echo mem-full ; cat /proc/meminfo'
    she 'echo still-starts ; wc < /tmp/a'
    she 'rm /tmp/b'
    she 'seq 1 5000 > /tmp/e'
    she 'echo refilled ; wc < /tmp/e'
    she 'for i in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34] { sleep 3 & }'
    she 'echo bomb-thrown'
    sleep 4
    she 'echo after-bomb ; ls /bin | wc'
    she 'echo mem-end ; cat /proc/meminfo ; cat /proc/stacks'
    say 'halt 0\r'
else
    bad "memory: the shell never printed its prompt"
fi
qemu_wait; rc=$?
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/mem.out | grep -v '^\[hamsh:stage' > $B/mem.txt
M=$B/mem.txt
grep -v '^she-[0-9]*-done$\|^$' $M | sed 's/^/    /'
[ $rc -eq 0 ] && ok "memory: 'halt 0' ended the run with status 0" || bad "memory: exit status $rc"
NPROG=$(ls $B/user | grep -cv '\.')
after() { awk -v m="$1" -v n="${3:-1}" '$0==m{f=1; next} f&&n>0{print; n--}' $M | grep -Eq -- "$2"; }   # after <mark line> <regex> [lines]
expect "memory: /proc/meminfo names the kernel heap's largest free block, the file data and the reserve" $M '^KernelReserve: +[1-9][0-9]* kB$'
expect "memory: a copy into a full / is refused, and cp says so" $M '^cp: short write to /tmp/c$'
expect "memory: ... and the kernel tells the writer on its descriptor 2 (ENOSPC), once" $M "^cp: write: no space left"
expect "memory: ... so a program that ignores what write returns (seq) does not fail silently" $M "^seq: write: no space left"
after mem-full '^FileDataRefused: +[1-9]' 20 && ok "memory: /proc/meminfo counts the refused file-data allocations" || bad "memory: no FileDataRefused count after the fill"
blk="$(awk '$0=="mem-full"{f=1} f&&/^KernelHeapBlock:/{print $2; exit}' $M)"; rsv="$(awk '/^KernelReserve:/{print $2; exit}' $M)"; fd="$(awk '$0=="mem-full"{f=1} f&&/^FileData:/{print $2; exit}' $M)"
echo "[test] info: with / full: file data $fd kB, largest free block of the kernel heap $blk kB while cat runs (the reserve is $rsv kB)"
[ -n "$fd" ] && [ "$fd" -gt 1000 ] && ok "memory: / took what the heap had ($fd kB of file data) ..." || bad "memory: file data after the fill: '$fd' kB"
after still-starts '^200000 200000 1288895$' 3 && ok "memory: ... and a program still starts (the reserve: one process): wc < /tmp/a" || bad "memory: wc did not run with / full"
after refilled '^5000 5000 23893$' 3 && ok "memory: rm gives the memory back: the file that was refused can be written" || bad "memory: after rm the file was not written"
nref="$(grep -c '^hamsh: cannot start: sleep$' $M)"; njob="$(grep -cE '^\[[0-9]+\] [0-9]+$' $M)"
# Since the shell collects ended jobs before it starts a program, the first
# `sleep 3` may have ended and made room before the last is started: all 34
# can start.  (Refusals and their message: the retired Feather's session,
# tag feather-legacy, where fourteen did not fit.)
[ $((nref + njob)) = 34 ] && ok "memory: 34 background jobs in a row: $njob started, $nref refused, each with a message" || bad "memory: $njob jobs started and $nref refused, of 34"
[ "$nref" = 0 ] || expect "memory: ... and the kernel's reason on the shell's descriptor 2" $M 'hamsh: out of memory: no new process \(rfork: out of process slots or memory\)$'
after after-bomb "^$NPROG $NPROG [0-9]+\$" 40 && ok "memory: when the jobs have ended, commands start again" || bad "memory: no pipeline after the burst of jobs"
grep -q 'fault\|FAULT\|ended:' $M && bad "memory: a fault was reported during the session" || ok "memory: no fault, no hang: every command was answered"
nmark="$(grep -c '^she-[0-9]*-done$' $M)"
[ "$nmark" = "$e" ] && ok "memory: all $e commands were answered" || bad "memory: $nmark of $e commands answered"
grep '^handler stack\|^kernel stack of a process\|^the most user' $M | sed 's/^/[test] info: /'
# Pipelines, each typed as a line with the next line typed while it runs
# (tests/shell/pipestress.py).  Until 2026-12-04 about one in 4,000 never
# finished: a vfork child preempted inside exec let its parent out of rfork
# before it counted as held (kernel/proc.ad, proc_exec; handbook 6.4).  A
# bounded run here, and loops of the shell's own; on a hang the kernel's
# state (Ctrl-\, kernel/kdump.ad) is in the log.  Both runs are a number
# of pipelines, not a time: with 30 s and 40 s of the PC's time for at least
# 200 and 500 of them, a PC loaded with other emulators got through 400 of
# the loops' and the check failed without a hang (and 20 s before that).
# What says "hang" is 8 s without a single pipeline finishing.
python3 -I tests/shell/pipestress.py --qemu $B/hmicro.elf --machine $MACHINE --line --count 400 --stall 8 $B/pipestress-line.out > /dev/null 2>&1; prc=$?
python3 -I tests/shell/pipestress.py --qemu $B/hmicro.elf --machine $MACHINE --count 1000 --stall 8 \
    --cmd 'free | wc -l' --cmd 'seq 1 300 | sort -r | head -2 | wc' $B/pipestress-loop.out > /dev/null 2>&1; prc2=$?
pl="$(sed -n 's/^RESULT \([0-9]*\) pipelines.*/\1/p' $B/pipestress-line.out)"; pp="$(sed -n 's/^RESULT \([0-9]*\) pipelines.*/\1/p' $B/pipestress-loop.out)"
[ $prc -eq 0 ] && [ "${pl:-0}" -eq 400 ] && ok "pipelines: ${pl} typed one by one, the next line typed while each ran: every one finished" \
    || { bad "pipelines typed one by one: $(grep -c HANG $B/pipestress-line.out) hang(s) in ${pl:-?} ($B/pipestress-line.out has the kernel's state)"; sed -n '/kdump\]/,/ready:/p' $B/pipestress-line.out | head -30; }
[ $prc2 -eq 0 ] && [ "${pp:-0}" -eq 1000 ] && ok "pipelines: ${pp} turns of a loop of the shell's, each a two-stage and a four-stage pipeline: every one finished" \
    || { bad "pipelines in loops: $(grep -c HANG $B/pipestress-loop.out) hang(s) in ${pp:-?} ($B/pipestress-loop.out)"; sed -n '/kdump\]/,/ready:/p' $B/pipestress-loop.out | head -30; }
fi
if want 10; then
echo "[test] === 10b. PJRC's bootloader from software: halt loader, echo loader > /dev/power/ctl (boards/teensy41/board.ad t41_loader)"
# On the Teensy the command ends in BKPT #251, which the board's bootloader
# chip answers; here there is no bootloader, so the run shows that the
# command reaches that instruction: the fault report's pc is
# cpu_bkpt_loader's address, and the instruction there is BKPT #251.
qemu_start $B/hmicro.elf $B/loader1.out
if wait_for "ed-readline-first"; then say 'halt loader\r'; fi
qemu_wait; lrc=$?
[ $lrc -eq 76 ] && ok "halt loader: exit status 76 (on the Teensy: the restart into PJRC's bootloader)" || bad "halt loader: status $lrc"
qemu_start $B/hmicro.elf $B/loader2.out
if wait_for "ed-readline-first"; then say 'echo loader > /dev/power/ctl\r'; fi
qemu_wait
bk="$($NM $B/hmicro.elf | awk '$3 == "cpu_bkpt_loader" {print $1}')"
fpc="$(tr -d '\r' < $B/loader2.out | sed -n 's/^  pc    = 0x\([0-9a-f]*\)$/\1/p' | tail -1)"
bi="$($OBJDUMP -d --triple=thumbv7em $B/hmicro.elf | grep -A1 '<cpu_bkpt_loader>:' | tail -1)"
if grep -q '^loader: BKPT #251' $B/loader2.out && [ -n "$bk" ] && [ "$((16#${fpc:-0}))" = "$((16#$bk))" ] && echo "$bi" | grep -q 'bkpt.*#0xfb'; then
    ok "echo loader > /dev/power/ctl reaches BKPT #251 (the fault report's pc is cpu_bkpt_loader, 0x$bk)"
else
    bad "echo loader > /dev/power/ctl: pc ${fpc:-none}, cpu_bkpt_loader ${bk:-none}, instruction '${bi}'"
fi
fi
if want 11; then
echo "[test] === 11. flash: the file system over a NOR chip model, power cuts; then in the running system across emulator restarts (tests/flash/)"
# The file system's own image: every check a PASS line (tests/flash/run.sh).
bash tests/flash/run.sh $B $MACHINE > $B/fstest.log 2>&1; frc=$?
grep -E '^(INFO|FAIL|--)' $B/fstest.txt | sed 's/^/[test] flash: /'
[ $frc -eq 0 ] && ok "flash: norfs over the chip model: $(grep -c '^PASS ' $B/fstest.txt) checks, among them $(sed -n 's/^INFO   power cuts: //p' $B/fstest.txt) power cuts" || { bad "flash: the file system test"; tail -5 $B/fstest.log; }
# hmfs, the copy-on-write file system for the card and the flash, over the
# chip model and a card model: power cuts in every write (tests/hmfs/run.sh).
bash tests/hmfs/run.sh $B $MACHINE > $B/hmtest.log 2>&1; frc=$?
grep -E '^(INFO|FAIL|--)' $B/hmtest.txt | sed 's/^/[test] hmfs: /'
[ $frc -eq 0 ] && ok "hmfs: over the flash and card models: $(grep -c '^PASS ' $B/hmtest.txt) checks, among them $(sed -n 's/^INFO   power cuts: //p' $B/hmtest.txt | awk '{s+=$1} END{print s}') power cuts" || { bad "hmfs: the file system test"; tail -5 $B/hmtest.log; }
# ... and in the running system: the card's /sd/hamnix.fs at /n/card across
# emulator runs, read on the PC by tools/hmfs.py; the emulator stopped dead
# while it writes (tests/hmfs/card_session.py).
python3 -I tests/hmfs/card_session.py $B $MACHINE > $B/hmfs-card.txt 2>&1; hcrc=$?
grep -v ' ok: ' $B/hmfs-card.txt | sed 's/^/[test] /'
nhc="$(grep -c '^\[hmfs\] ok: ' $B/hmfs-card.txt)"
[ $hcrc -eq 0 ] && ok "hmfs: the card's /n/card in the running system: $nhc checks" || bad "hmfs: the card's /n/card: status $hcrc ($B/hmfs-card.txt)"
# Long names through the shell's tools on the RAM file system, the card's
# FAT and the card's hmfs: made whole, or refused aloud; never a cut name
# (tests/shell/names_test.py).
python3 -I tests/shell/names_test.py $B $MACHINE > $B/names.txt 2>&1; nmrc=$?
grep -v ' ok: ' $B/names.txt | sed 's/^/[test] /'
[ $nmrc -eq 0 ] && ok "names: long names on /tmp, /sd and /n/card: $(grep -c '^\[names\] ok: ' $B/names.txt) checks" || bad "names: long names: status $nmrc ($B/names.txt)"
# A directory of 900 and 1000 files on the same three: listed whole by ls,
# the shell, cp -r, rm -r, a 9P mount and a union (tests/shell/bigdir_test.py).
python3 -I tests/shell/bigdir_test.py $B $MACHINE > $B/bigdir.txt 2>&1; bdrc=$?
grep -v ' ok: ' $B/bigdir.txt | sed 's/^/[test] /'
[ $bdrc -eq 0 ] && ok "bigdir: directories of 900 and 1000 files on /tmp, /sd and /n/card: $(grep -c '^\[bigdir\] ok: ' $B/bigdir.txt) checks" || bad "bigdir: large directories: status $bdrc ($B/bigdir.txt)"
# What took less than it was given and said nothing: a builtin's output in
# a pipeline, a redirection's reason, export, a long glob (tests/shell/silent_test.py).
python3 -I tests/shell/silent_test.py $B $MACHINE > $B/silent.txt 2>&1; slrc=$?
grep -v ' ok: ' $B/silent.txt | sed 's/^/[test] /'
[ $slrc -eq 0 ] && ok "silent: nothing dropped without a word: $(grep -c '^\[silent\] ok: ' $B/silent.txt) checks" || bad "silent: status $slrc ($B/silent.txt)"
# The shell, 9P and tools/norfs.py, with the chip's content carried from
# one emulator run to the next (tests/flash/session.py).
python3 -I tests/flash/session.py $B $MACHINE > $B/flash-session.txt 2>&1; frc=$?
cat $B/flash-session.txt
nf="$(grep -c '^\[flash\] ok: ' $B/flash-session.txt)"
[ $frc -eq 0 ] && [ "$nf" = 66 ] && ok "flash: sessions across resets, 9P, the PC tool: $nf checks" || bad "flash: sessions: status $frc, $nf of 66 checks ok"
# The board's default runlevel on the card, for a board whose /etc is memory
# (tests/sd/runlevel_card.py): init default N, the card carried to a new
# emulator, a card written on the PC, no card.
echo "[test] --- 11b. the default runlevel kept on the card: init default N (tests/sd/runlevel_card.py)"
python3 -I tests/sd/runlevel_card.py $B $MACHINE > $B/runlevel-card.txt 2>&1; crc=$?
cat $B/runlevel-card.txt
nc="$(grep -c '^\[card\] ok: ' $B/runlevel-card.txt)"
[ $crc -eq 0 ] && [ "$nc" = 18 ] && ok "default runlevel on the card: $nc checks" || bad "default runlevel on the card: status $crc, $nc of 18 checks ok"
# A card as sold: a partition table and the FAT32 volume in a partition
# (tests/sd/partition_card.py).
echo "[test] --- 11c. a card with a partition table (tests/sd/partition_card.py)"
python3 -I tests/sd/partition_card.py $B $MACHINE > $B/partition-card.txt 2>&1; prc=$?
cat $B/partition-card.txt
np="$(grep -c '^\[part\] ok: ' $B/partition-card.txt)"
[ $prc -eq 0 ] && [ "$np" = 12 ] && ok "a card with a partition table: $np checks" || bad "a card with a partition table: status $prc, $np of 12 checks ok"
# The home directory on the card, for a board whose /home is memory
# (tests/sd/home_card.py): /sd/home made and bound over /home at boot, files
# and directories with long names written in ~, the card read on the PC and
# carried to a new emulator; no card.
echo "[test] --- 11d. the home directory on the card (tests/sd/home_card.py)"
python3 -I tests/sd/home_card.py $B $MACHINE > $B/home-card.txt 2>&1; hrc=$?
cat $B/home-card.txt
nh="$(grep -c '^\[home\] ok: ' $B/home-card.txt)"
[ $hrc -eq 0 ] && [ "$nh" -ge 21 ] && ok "home directory on the card: $nh checks" || bad "home directory on the card: status $hrc, $nh checks ok (21, or 22 where the PC has fsck.fat)"
# The shell's history file, written as each line is entered
# (tests/sd/history_card.py): the emulator stopped without exit or halt and
# the history there at the next boot, from the card; shells that read no
# prompt write none; several writers, whole lines; the file cut to its
# newest lines; the same in a memory home.
echo "[test] --- 11e. the history file written at every command (tests/sd/history_card.py)"
python3 -I tests/sd/history_card.py $B $MACHINE > $B/history-card.txt 2>&1; hirc=$?
cat $B/history-card.txt
nhi="$(grep -c '^\[hist\] ok: ' $B/history-card.txt)"
[ $hirc -eq 0 ] && [ "$nhi" -ge 28 ] && ok "history written at every command: $nhi checks" || bad "history written at every command: status $hirc, $nhi checks ok (28, or 29 where the PC has fsck.fat)"
# Directories removed on the card (rmdir, rm -r) and its count of free
# clusters kept (tests/sd/rmdir_card.py): the card read on the PC, fsck.fat
# without a word.
echo "[test] --- 11f. rmdir and rm -r on the card, the free-cluster count (tests/sd/rmdir_card.py)"
python3 -I tests/sd/rmdir_card.py $B $MACHINE > $B/rmdir-card.txt 2>&1; rdrc=$?
cat $B/rmdir-card.txt
nrd="$(grep -c '^\[rmdir\] ok: ' $B/rmdir-card.txt)"
[ $rdrc -eq 0 ] && [ "$nrd" -ge 15 ] && ok "rmdir and rm -r on the card: $nrd checks" || bad "rmdir and rm -r on the card: status $rdrc, $nrd checks ok (15, or 16 where the PC has fsck.fat)"
# A card pulled out, put in and changed while the system runs
# (tests/sd/swap_card.py): the test writes the RAM disk through QEMU's
# debugger port; open files die, nothing of one card reaches the next, a
# card put in after a boot without one.
echo "[test] --- 11g. a card pulled, put in and changed while the system runs (tests/sd/swap_card.py)"
python3 -I tests/sd/swap_card.py $B $MACHINE > $B/swap-card.txt 2>&1; swrc=$?
cat $B/swap-card.txt
nsw="$(grep -c '^\[swap\] ok: ' $B/swap-card.txt)"
[ $swrc -eq 0 ] && [ "$nsw" -ge 23 ] && ok "a card pulled, put in and changed: $nsw checks" || bad "a card pulled, put in and changed: status $swrc, $nsw checks ok (23, or 27 where the PC has fsck.fat)"
# Names outside ASCII on the card (tests/sd/utf8_card.py): a card made on
# the PC (mkfs.fat, mtools in UTF-8) listed, opened and written in UTF-8,
# read back on the PC (mtools, the aliases, fsck.fat) and after a restart.
echo "[test] --- 11g2. names in UTF-8 on the card: a card from the PC, names made on the device (tests/sd/utf8_card.py)"
python3 -I tests/sd/utf8_card.py $B $MACHINE > $B/utf8-card.txt 2>&1; u8rc=$?
cat $B/utf8-card.txt
nu8="$(grep -c '^\[utf8card\] ok: ' $B/utf8-card.txt)"
[ $u8rc -eq 0 ] && [ "$nu8" -ge 14 ] && ok "names in UTF-8 on the card: $nu8 checks" || bad "names in UTF-8 on the card: status $u8rc, $nu8 checks ok (14, or 15 where the PC has fsck.fat)"
# The script that tries the card's driver on a real board (tests/sd/
# board_check.py, run at the Teensy's prompt), on the emulator's card: it
# ends with "board-check: ok", and with FAILED on a file that is wrong.
echo "[test] --- 11g3. the board's card check on the emulator's card (tests/sd/board_check_card.py)"
python3 -I tests/sd/board_check_card.py $B $MACHINE > $B/board-check.txt 2>&1; bcrc=$?
cat $B/board-check.txt
nbc="$(grep -c '^\[board\] ok: ' $B/board-check.txt)"
[ $bcrc -eq 0 ] && [ "$nbc" -ge 8 ] && ok "the board's card check: $nbc checks" || bad "the board's card check: status $bcrc, $nbc checks ok (8, or 9 where the PC has fsck.fat)"
# The clock, the time zone, dates on files, SNTP (tests/time/time_test.py):
# /dev/time and /dev/timezone, date, ls -l, the card's times read on the PC,
# sntp against servers of the test's own on 127.0.0.1.
echo "[test] --- 11h. the clock, the time zone, dates on files, sntp (tests/time/time_test.py)"
python3 -I tests/time/time_test.py $B $MACHINE > $B/time-test.txt 2>&1; tirc=$?
cat $B/time-test.txt
nti="$(grep -c '^\[time\] ok: ' $B/time-test.txt)"
[ $tirc -eq 0 ] && [ "$nti" -ge 22 ] && ok "the clock, the time zone, dates on files, sntp: $nti checks" || bad "the clock, the time zone, dates on files, sntp: status $tirc, $nti checks ok (22, or 23 where the PC has fsck.fat)"
# Users and permissions (tests/users/users_test.py; docs/users.md): the
# host owner's listings, a shell that becomes none and is refused each
# forbidden thing, usertest (the system calls), the owner afterwards, the
# flash file system's owners and modes across a restart and on a chip
# written before they existed.
echo "[test] --- 11i. users and permissions: the host owner and none (tests/users/users_test.py)"
python3 -I tests/users/users_test.py $B $MACHINE > $B/users-test.txt 2>&1; usrc=$?
cat $B/users-test.txt
nus="$(grep -c '^\[users\] ok: ' $B/users-test.txt)"
[ $usrc -eq 0 ] && [ "$nus" = 65 ] && ok "users and permissions: $nus checks" || bad "users and permissions: status $usrc, $nus of 65 checks ok"
# Moving files and talking to the web (tests/net/web_test.py; docs/net.md
# 2b): hget against a server of the test's own, httpd read from this PC
# through a forwarded port (no escape from its directory), and, where the
# image has /bin/ssh and this PC OpenSSH, scp and sftp both ways, also as
# the user none.  Everything on 127.0.0.1.
echo "[test] --- 11j. hget, httpd, scp and sftp (tests/net/web_test.py)"
python3 -I tests/net/web_test.py $B $MACHINE > $B/web-test.txt 2>&1; wbrc=$?
cat $B/web-test.txt
nwb="$(grep -c '^\[web\] ok: ' $B/web-test.txt)"
wwb=26; [ -e $B/user/ssh ] && command -v scp >/dev/null && command -v sftp >/dev/null && command -v ssh-keygen >/dev/null && wwb=35
[ $wbrc -eq 0 ] && [ "$nwb" = $wwb ] && ok "hget, httpd, scp and sftp: $nwb checks" || bad "hget, httpd, scp and sftp: status $wbrc, $nwb of $wwb checks ok"
# TLS 1.3 (tests/net/tls_test.py; docs/net.md 2c): hget https:// against
# OpenSSL's s_server on this PC with certificates of the test's own, every
# kind of key, both ciphers, and each way a certificate can be wrong.
# Everything on 127.0.0.1.
echo "[test] --- 11k. TLS: hget https:// (tests/net/tls_test.py)"
if command -v openssl >/dev/null && python3 -c 'import cryptography' 2>/dev/null; then
    python3 -I tests/net/tls_test.py $B $MACHINE > $B/tls-test.txt 2>&1; tlrc=$?
    cat $B/tls-test.txt
    ntl="$(grep -c '^\[tls\] ok: ' $B/tls-test.txt)"
    [ $tlrc -eq 0 ] && [ "$ntl" = 27 ] && ok "TLS, hget https: $ntl checks" || bad "TLS, hget https: status $tlrc, $ntl of 27 checks ok"
else
    bad "TLS: this PC needs openssl and Python's cryptography for tests/net/tls_test.py"
fi
fi
if want 12; then
echo "[test] === 12. the shell and the programs answer as version 0.8 did; no limit is lower; memory refused (tests/shell/diff, tests/shell/oom_inject.sh)"
# The line editor and a line longer than the terminal is wide: typed at a
# 40-column terminal of the test's own, its screen looked at after every key
# (tests/shell/linewrap_check.py; docs/handbook.md 8.6b).
python3 -I tests/shell/linewrap_check.py $B $MACHINE > $B/linewrap.txt 2>&1; lrc=$?
cat $B/linewrap.txt
nl="$(grep -c '^\[wrap\] ok: ' $B/linewrap.txt)"
[ $lrc -eq 0 ] && [ "$nl" = 17 ] && ok "line editor, a line longer than the terminal: $nl checks" || bad "line editor, long lines: status $lrc, $nl of 17 checks ok"
if [ "$MACHINE" = mps2-an500 ]; then
# Four sessions (the language, the shell, every program, the system from the
# prompt) typed at this image and compared, command by command, with what
# 0.8 printed (tests/shell/diff/expected, recorded on this QEMU machine);
# the differences that are meant are listed in tests/shell/diff/intended.
bash tests/shell/diff/run.sh check $B/hmicro.elf $B/shelldiff > $B/shelldiff.log 2>&1; drc=$?
grep '^\[shelldiff\]' $B/shelldiff.log
nsame="$(sed -n 's/^\[shelldiff\] [a-z]*: [0-9]* commands, \([0-9]*\) the same.*/\1/p' $B/shelldiff.log | awk '{s+=$1} END{print s}')"
[ $drc -eq 0 ] && ok "as 0.8: ${nsame:-?} commands answered exactly as 0.8 answered them, the rest are the listed intended differences" \
    || { bad "as 0.8: a command is answered differently ($B/shelldiff.log)"; grep -A12 '^compare: #' $B/shelldiff.log | head -60; }
# Every limit (words of a command, variables, functions, depth ...) at a
# ladder of sizes: none is lower than what 0.8 managed (expected/limits.min).
bash tests/shell/diff/run.sh limits $B/hmicro.elf $B/shelllimits > $B/shelllimits.log 2>&1; lrc=$?
cat $B/shelllimits.log
[ $lrc -eq 0 ] && ok "limits: $(grep -c . tests/shell/diff/expected/limits.min) limits tried at a ladder of sizes, none lower than in 0.8" || bad "limits: a limit is lower than in 0.8 ($B/shelllimits.log)"
# Memory refused on purpose (an instrumented image of its own, build/oom).
ADDER=$ADDER bash tests/shell/oom_inject.sh > $B/oom_inject.log 2>&1; orc=$?
cat $B/oom_inject.log
[ $orc -eq 0 ] && ok "memory refused: $(grep -c '^\[oom\] ok' $B/oom_inject.log) runs; errors are reported, nothing faults, what was defined stays; with no growth at all the everyday commands still work; with no block able to grow and pieces given, every answer is the one with room to grow" || bad "memory refused: $(grep -c '^\[oom\] FAIL' $B/oom_inject.log) runs failed ($B/oom_inject.log)"
# A long session: 17 jobs in another order every round; nothing leaks, every
# command prints what it printed the first time (tests/shell/soak.py).
python3 -I tests/shell/soak.py $B/hmicro.elf $B/soak 5 1 qemu > $B/soak.log 2>&1; src=$?
cat $B/soak.log
[ $src -eq 0 ] && ok "soak: $(sed -n 's/^soak: \([0-9]* rounds of [0-9]* jobs ([0-9]* commands)\).*/\1/p' $B/soak.log): the same answers every round, the shell's heap and the kernel's heap do not grow" || bad "soak: $(grep -c PROBLEM $B/soak.log) problems ($B/soak.log)"
# Long loops and scripts in one line, in the foreground and in a background
# shell at once: collected while they run (tests/shell/loops.sh).
bash tests/shell/loops.sh qemu $B/hmicro.elf > $B/loops.log 2>&1; lprc=$?
cat $B/loops.log
[ $lprc -eq 0 ] && ok "loops: $(grep -c '^\[loops\] ok' $B/loops.log) checks: loops of thousands of turns and a sourced script, with a background shell looping 300 times with programs; their garbage collected as they ran" || bad "loops: $(grep -c '^\[loops\] FAIL' $B/loops.log) checks failed ($B/loops.log)"
# Bytes at the console that nobody typed (tests/shell/fuzz_console.py): the
# echo of a PC terminal line left in its default mode (the shell must not
# take its own output as commands), ModemManager's probes, a broken
# handshake of the host tool, random bytes.  The shell answers afterwards
# and there is one shell.
python3 -I tests/shell/fuzz_console.py $B/hmicro.elf > $B/fuzz_console.log 2>&1; frc=$?
cat $B/fuzz_console.log
[ $frc -eq 0 ] && ok "console: $(grep -c '^\[fuzz\] ok' $B/fuzz_console.log) streams nobody typed (a terminal's echo of the shell's own output, modem probes, a broken handshake, random bytes): the shell answers afterwards, one shell, nothing was started" || bad "console: $(grep -c '^\[fuzz\] FAIL' $B/fuzz_console.log) streams left the shell wrong ($B/fuzz_console.log)"
else
echo "[test] (recorded on the Cortex-M7 QEMU machine; not repeated on $MACHINE)"
fi
fi
if want 13; then
echo "[test] === 13. the hamsh language engine (lib/py) on the PC: the compatibility corpus (tests/pycompat: MicroPython-style scripts and MicroPython's tests/basics)"
if B=$B/pyhost ADDER=$ADDER bash tests/pycompat/host.sh > $B/pyhost.log 2>&1; then
    python3 -I tests/pycompat/hostrun.py $B/pyhost/pyhost --check tests/pycompat/passing.txt > $B/pycompat.log 2>&1; prc=$?
    grep '^\[pyhost\]' $B/pycompat.log | grep -v REGRESSION
    [ $prc -eq 0 ] && ok "engine: $(sed -n 's/^\[pyhost\] all: //p' $B/pycompat.log); none of the $(grep -vc '^#' tests/pycompat/passing.txt) that passed before fails" || bad "engine: a test that passed before fails ($B/pycompat.log)"
else
    bad "engine: the PC build failed ($B/pyhost.log)"
fi
# lib/utf8.ad (UTF-8 and UTF-16 at the system's edges: mtpd's MTP strings,
# the card's long names, ID3 tags) on the PC against Python's codecs
# (tests/utf8): the M7 board's run only, nothing of it is the board's.
if [ "$MACHINE" = mps2-an500 ]; then
    if B=$B/utf8host ADDER=$ADDER bash tests/utf8/host.sh > $B/utf8host.log 2>&1; then
        python3 -I tests/utf8/utf8_test.py $B/utf8host/utf8host > $B/utf8.txt 2>&1; urc=$?
        nu="$(grep -c '^\[utf8\] ok: ' $B/utf8.txt)"
        [ $urc -eq 0 ] && [ "$nu" = 8 ] && ok "utf8: lib/utf8.ad on the PC against Python's codecs and unicodedata: $nu checks" || { bad "utf8: status $urc, $nu of 8 checks ok ($B/utf8.txt)"; grep FAIL $B/utf8.txt | head -5; }
    else
        bad "utf8: the PC build of tests/utf8/utf8host.ad failed ($B/utf8host.log)"; cat $B/utf8host.log
    fi
fi
# ... and on the board: the modules written in Python, imported and used by
# hamsh in the emulator (instructions counted: no clock of the PC's in it)
python3 -I tests/pycompat/bench.py --dir tests/pycompat/ondev --elf $B/hmicro.elf --machine $MACHINE --out $B/pyondev --check > $B/pyondev.log 2>&1 \
    && ok "engine: on the board, the modules written in Python: $(grep -c '^ok: ' $B/pyondev.log) scripts print what they should (json, re, asyncio, binascii collections io errno random)" \
    || { bad "engine: a module script on the board ($B/pyondev.log)"; grep '^FAIL' $B/pyondev.log | cut -c1-300; }
fi
if want 14; then
echo "[test] === 14. Hamnix Micro on the PC: tools/hamnix (docs/hosted.md, tests/hosted/hosted_test.py)"
# The launcher started as a user starts it, with a throwaway data directory
# ($B/hosted/data, never ~/.local/share/hamnix-micro): what is missing is
# said; commands from a pipe, /n/host, the card and the flash chip kept from
# one start to the next, the forwarded 9P and ssh ports, a terminal (a pty),
# Ctrl-], SIGTERM, nothing left running.
python3 -I tests/hosted/hosted_test.py $B > $B/hosted.txt 2>&1; horc=$?
cat $B/hosted.txt
nho="$(grep -c '^\[hosted\] ok: ' $B/hosted.txt)"
[ $horc -eq 0 ] && [ "$nho" -ge 31 ] && ok "hosted: tools/hamnix: $nho checks" || bad "hosted: tools/hamnix: status $horc, $nho checks ok (33; one less without an ssh client, one less on a PC with no network address but 127.0.0.1)"
fi
if want 15; then
echo "[test] === 15. adderc, the compiler on the device (docs/onboard-compiler.md, tests/adderc/run.sh)"
# The board's adderc in /bin compiles the programs of tests/adderc/progs at the
# shell; they run and print what the same sources built the normal way print,
# byte for byte the files adderc built on the PC writes; errors name file:line.
case "$MACHINE" in mps2-an386) akind=qemu-m4;; *) akind=qemu;; esac
ADDER=$ADDER bash tests/adderc/run.sh $akind > $B/adderc-test.log 2>&1; arc=$?
grep -E 'FAIL|PASS' $B/adderc-test.log | head -20
nadc="$(grep -c ' ok: ' $B/adderc-test.log)"
[ $arc -eq 0 ] && ok "adderc: $nadc checks (tests/adderc/run.sh $akind)" || bad "adderc: status $arc, $nadc checks ok ($B/adderc-test.log)"
fi
if want 16; then
echo "[test] === 16. the phone (docs/phone.md): phoned, its AT state machine and SMS codec, against an emulated modem (tests/phone)"
# The emulated modem's own codec (tests/phone/smspdu.py) against known PDUs;
# then lib/phone compiled for the PC (tests/phone/host.sh) with the modem at
# its other end in a time of the test's own: the codec against the PC's, the
# scenarios, 1000 fuzzed runs.  The M7 board's run only: nothing of it is
# the board's.
if [ "$MACHINE" = mps2-an500 ]; then
    python3 -I tests/phone/smspdu.py > $B/phone-pdu.txt 2>&1 \
        && ok "phone: the emulated modem's SMS codec: $(grep -c '^\[pdu\] ok: ' $B/phone-pdu.txt) checks (known PDUs, packing, round trips)" \
        || { bad "phone: the emulated modem's SMS codec ($B/phone-pdu.txt)"; grep FAIL $B/phone-pdu.txt | head -5; }
    if B=$B/phonehost ADDER=$ADDER bash tests/phone/host.sh > $B/phonehost.log 2>&1; then
        python3 -I tests/phone/host_test.py $B/phonehost/phonehost --fuzz 1000 > $B/phone-host.txt 2>&1; phrc=$?
        cat $B/phone-host.txt
        nph="$(grep -c '^\[phone-host\] ok: ' $B/phone-host.txt)"
        [ $phrc -eq 0 ] && [ "$nph" = 263 ] && ok "phone: the AT state machine and the SMS codec on the PC: $nph checks (the generic modem, SIMCom's, Quectel's EG25-G)" || bad "phone: the AT state machine and the SMS codec on the PC: status $phrc, $nph of 258 checks ok"
    else
        bad "phone: the PC build of lib/phone failed ($B/phonehost.log)"; cat $B/phonehost.log
    fi
fi
# phoned in the system: the emulated modem on the board's fourth UART
# (/dev/eia2), the files of /phone, `phone` and `sms`, the stores across a
# restart of phoned and of the system.
python3 -I tests/phone/phone_test.py $B $MACHINE > $B/phone-test.txt 2>&1; ptrc=$?
cat $B/phone-test.txt
npt="$(grep -c '^\[phone\] ok: ' $B/phone-test.txt)"
[ $ptrc -eq 0 ] && [ "$npt" = 54 ] && ok "phone: phoned in the system: $npt checks" || bad "phone: phoned in the system: status $ptrc, $npt of 54 checks ok"
# ... with a log of 1000 messages (the conversations and one conversation
# from phoned's index, timed against the whole log), and with the emulator
# stopped dead three times while messages are taken from the modem
python3 -I tests/phone/biglog_test.py $B $MACHINE > $B/phone-biglog.txt 2>&1; pbrc=$?
cat $B/phone-biglog.txt
npb="$(grep -c '^\[biglog\] ok: ' $B/phone-biglog.txt)"
[ $pbrc -eq 0 ] && [ "$npb" = 10 ] && ok "phone: a log of 1000 messages, and the power cut while messages arrive: $npb checks" || bad "phone: the big log and the power cuts: status $pbrc, $npb of 10 checks ok"
# mobile data (docs/phone.md 10a): the emulated EG25-G with its multiplexer,
# a PPP server and a small internet behind it (tests/phone/modemdata.py);
# phoned, pppd and netd's packet interface, in a machine with no Ethernet.
# The M7 board's run only (it is four minutes, and nothing of it is the board's).
if [ "$MACHINE" = mps2-an500 ]; then
python3 -I tests/phone/data_test.py $B $MACHINE > $B/phone-data.txt 2>&1; pdrc=$?
cat $B/phone-data.txt
npd="$(grep -c '^\[data\] ok: ' $B/phone-data.txt)"
[ $pdrc -eq 0 ] && [ "$npd" = 14 ] && ok "phone: mobile data: $npd checks" || bad "phone: mobile data: status $pdrc, $npd of 14 checks ok"
fi
fi
# wasm, the WebAssembly runner (docs/wasm.md): WASI programs compiled on the
# PC (tools/wasm-sdk.sh) run from the card (tests/wasm/wasm_test.py).
python3 -I tests/wasm/wasm_test.py $B $MACHINE > $B/wasm-test.txt 2>&1; wrc=$?
cat $B/wasm-test.txt
nw="$(grep -c '^\[wasm\] ok: ' $B/wasm-test.txt)"
if grep -q '^\[wasm\] skipped: ' $B/wasm-test.txt; then
    ok "wasm: $(grep '^\[wasm\] skipped: ' $B/wasm-test.txt | sed 's/^\[wasm\] //')"
else
    [ $wrc -eq 0 ] && [ "$nw" = 25 ] && ok "wasm: WebAssembly programs: $nw checks" || bad "wasm: WebAssembly programs: status $wrc, $nw of 23 checks ok"
fi
# PLC: inputs latched per cycle (docs/plc.md): lib/plcrt's scan never sees an
# input change under it (tests/plc/latch_test.c, 48 checks of its own), and
# the RuSTy demo on /dev/gpio/0-1 when build/plc-sdk/plc-cc is there.
python3 -I tests/plc/plc_test.py $B $MACHINE > $B/plc-test.txt 2>&1; plrc=$?
cat $B/plc-test.txt
npl="$(grep -c '^\[plc\] ok: ' $B/plc-test.txt)"
npw=53
grep -q '^\[plc\] demo skipped: ' $B/plc-test.txt && npw=51
if grep -q '^\[plc\] skipped: ' $B/plc-test.txt; then
    ok "plc: $(grep '^\[plc\] skipped: ' $B/plc-test.txt | sed 's/^\[plc\] //')"
else
    [ $plrc -eq 0 ] && [ "$npl" = $npw ] && ok "plc: inputs latched per cycle: $npl checks" || bad "plc: inputs latched per cycle: status $plrc, $npl of $npw checks ok"
fi
echo
if [ $fails -eq 0 ]; then echo "[test] ALL TESTS PASSED"; exit 0; fi
echo "[test] $fails TEST(S) FAILED"; exit 1
