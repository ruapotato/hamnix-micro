#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Feather nRF52840 image's device files for a robot (docs/devices.md):
# pin changes, PWM, servos, the ADC, SPI, a second UART, I2C and the CardKB,
# /dev/random (Renode's own RNG model), in Renode.  The unchanged image
# (build/feather-nrf52840/hmicro.elf) with,
# added to the machine: Renode's own GPIOTE model, and this tree's models of
# the PWM units, the SAADC, SPIM2 with a device that answers (or MOSI wired
# to MISO), UARTE1 wired back to itself (tests/nrf52/renode/HmNrfRobot.cs,
# which says what each is), and TWIM0 with a CardKB and a memory on its bus
# (tests/nrf52/renode/HmNrfTwim.cs).
# EMULATOR ONLY: those models are this tree's reading of Nordic's
# product specification, the same reading as the drivers'.  None of the
# drivers has run on a chip.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E=build/feather-nrf52840/hmicro.elf
B=build/nrf52/renode-robot; mkdir -p $B
fails=0
ok()  { echo "[renode-robot] ok: $1"; }
bad() { echo "[renode-robot] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
[ -x "$RENODE" ] || { echo "[renode-robot] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode-robot] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
{ cat tests/nrf52/feather_nrf52840.repl; cat tests/nrf52/robot.repl; } > $B/feather_robot.repl
PORT=$(( 20000 + RANDOM % 20000 ))
# (the USB controller is not in this machine: its registers, which the
# image polls once at its start, are silenced, or the log is theirs)
{ echo "include @$(pwd)/tests/nrf52/renode/HmNrfRobot.cs"; echo "include @$(pwd)/tests/nrf52/renode/HmNrfTwim.cs"; bash tests/nrf52/renode_resc.sh $E $PORT $B/feather_robot.repl | sed 's/^start$/sysbus SilenceRange <0x40027000 0x1000>\nstart/'; } > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
( "$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin 2>&1 | { head -c 4000000; cat > /dev/null; } > $B/renode.log ) &
exec 8>$B/stdin
HM_MONITOR=$B/stdin python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT "${SESSION:-tests/nrf52/robot_session.txt}" $B/console.raw 2> $B/driver.log
drc=$?
echo quit >&8 2>/dev/null; exec 8>&-
sleep 1
for p in $(pgrep -f "include @$(pwd)/$B/session.resc"); do kill $p 2>/dev/null; done
wait 2>/dev/null; rm -f $B/stdin
cat $B/driver.log
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console.raw | grep -v '^\[hamsh:stage' > $B/console.txt
S=$B/console.txt
sed 's/^/    /' $S
[ "$drc" = 0 ] && ok "every command was answered" || bad "$drc waits failed (driver.log)"
M=$B/renode.log
pwm() { grep -o 'HmNrfPwm.*' $M | grep -Fxq -- "$2" && ok "$1" || bad "$1 (the model did not log: $2)"; }
after() { sed -n "/^$1\$/{n;p;}" $S | head -1; }       # the line after a mark
is() { [ "$(after $2)" = "$3" ] && ok "$1" || bad "$1 (after $2: '$(after $2)', expected '$3')"; }
grep -q 'RULE' $M && { bad "a model reports a broken rule"; grep -o 'HmNrf.*RULE.*' $M | head -5; } || ok "no model saw a rule broken (buffers in RAM, pin selection only while disabled, enabled before use, single-ended, counts)"
expect "the files are there" $S '^gpioev$'
[ "$(grep -c '^\(pwm\|servo\|adc\|spi\|uart\|ticks\)$' $S)" -ge 6 ] && ok "/dev has pwm, servo, adc, spi, uart, ticks" || bad "/dev lacks one of pwm servo adc spi uart ticks"
expect "/dev/ticks is a number" $S '^[0-9]{3,}$'
# I2C (TWIM0) and the CardKB
grep -q 'HmNrfTwim: RULE' $M && bad "the TWIM model saw a rule broken: $(grep -o 'HmNrfTwim: RULE.*' $M | sort | uniq -c | head -3 | tr '\n' ';')" || ok "TWIM: no rule broken (no START during a transfer or before STOP after an error, buffers in RAM, pins set while disabled)"
is "I2C: the CardKB answers 0 when no key is waiting" I2CK 00
is "I2C: a write of 5 bytes to the memory at 0x50 is acknowledged" I2CW ok
is "I2C: ... and reads back (pointer write, then a read of 4)" I2CR "de ad be ef"
is "I2C: an address nobody answers is a NACK" I2CNACK nack
is "I2C: after a NACK the bus works again" I2CAFTER de
is "I2C: 32 bytes, the most a transfer takes, written (pointer + 31) and read back" I2C32 "00 11 22 33 44 55 66 77 88 99 aa bb cc dd ee ff 01 12 23 34 45 56 67 78 89 9a ab bc cd de ef 00"
grep -q 'HmNrfTwim: write 0x50 32 bytes: 40 00 11' $M && grep -q 'HmNrfTwim: read 0x50 32 bytes: 00 11' $M && ok "... the model saw one 32-byte write and one 32-byte read" || bad "the 32-byte write and read are not in the model's log"
expect "a 33-byte write is refused" $S '^i2c-33 status 1$'
[ "$(grep -c '^typed-on-cardkb$' $S)" -ge 2 ] && ok "CardKB: a command typed on it runs, and up arrow + Enter runs it again from the history" || bad "CardKB: 'typed-on-cardkb' printed $(grep -c '^typed-on-cardkb$' $S) times, expected 2 (typed, then up arrow + Enter)"
expect "CardKB: Fn+C is Ctrl-C: the running sleep was ended" $S '^after-ctrl-c$'
is "CardKB unplugged: its address is not acknowledged" I2CUNPLUG nack
expect "CardKB plugged in again: it types again (polling went on)" $S '^replugged$'
[ "$(sed -n '/^I2CSHARE$/{n;p;n;p;}' $S | tr -s ' ' | sed 's/^ //' | tr '\n' '/')" = "100 300 900/100/" ] \
    && ok "the bus shared: 100 rounds of the shell on the memory while the CardKB was polled, every read right" \
    || bad "the bus shared: '$(sed -n '/^I2CSHARE$/{n;p;n;p;}' $S | tr '\n' '/')', expected 100 lines all '5a a5 c3'"
expect "... and what was typed on the CardKB meanwhile ran after it" $S '^cardkb-during-loop$'
expect "a pin driven high from outside: the waiting reader gets 'level clock count'" $S '^1 [0-9]+ 1$'
[ "$(after EV7A | tr -s ' ')" = "0 0 0" ] && ok "falling only: the rising edge is not reported" || bad "falling only: the rising edge was reported ($(after EV7A))"
[[ "$(after EV7B)" =~ ^0\ [0-9]+\ 1$ ]] && ok "... and the falling edge is" || bad "the falling edge: '$(after EV7B)'"
ev1=$(sed -n '/^EVB$/{n;p;}' $S | head -1); ev2=$(sed -n '/^EVB$/{n;n;p;}' $S | head -1); ev3=$(sed -n '/^EVB$/{n;n;n;p;}' $S | head -1)
[[ "$ev1" =~ ^0\ ([0-9]+)\ 1$ ]] && t1=${BASH_REMATCH[1]} && [[ "$ev2" =~ ^1\ ([0-9]+)\ 2$ ]] && [ "${BASH_REMATCH[1]}" -gt "$t1" ] \
    && ok "the user switch: a press (0) and its release (1), in order, the second later ($ev1 / $ev2)" || bad "the user switch: '$ev1' / '$ev2', expected '0 T 1' then '1 T2 2'"
[ "$ev3" = 1 ] && ok "... and the switch's gpio file reads 1 (released) afterwards" || bad "the switch's gpio file after release: '$ev3'"
# PWM
pwm "PWM0, 1 kHz, a quarter on the red LED's pin" "HmNrfPwm0: period 1000 us; ch0 pin 47 high 250 us"
is "the unit's file reads the setting back" PWM0 "period 1000"
pwm "PWM1, 20 ms, 1.5 ms high on pin 6 (channel 2)" "HmNrfPwm1: period 20000 us; ch2 pin 6 high 1500 us"
expect "a pin PWM has: its gpio file refuses a write, with the reason" $S '^gpio-while-pwm status 1$'
expect "... a second PWM output is refused the pin" $S '^pwm-pin-twice status 1$'
expect "... the console's pin is nobody's to take" $S '^pwm-console-pin status 1$'
expect "a period the counter cannot make is refused" $S '^pwm-period status 1$'
expect "after 'off' the pin is the gpio file's again" $S '^gpio-after-pwm status 0$'
pwm "'off' stops the unit" "HmNrfPwm1: stopped"
# servos
pwm "servo 0: 1500 us at 50 Hz on pin 5" "HmNrfPwm3: period 20000 us; ch0 pin 5 high 1500 us"
pwm "deg 0 is the lower limit" "HmNrfPwm3: period 20000 us; ch0 pin 5 high 500 us"
pwm "deg 180 the upper" "HmNrfPwm3: period 20000 us; ch0 pin 5 high 2500 us"
expect "a pulse outside the limits is refused" $S '^servo-limit status 1$'
pwm "two servos at once: 2500 and 1500 us (deg 90)" "HmNrfPwm3: period 20000 us; ch0 pin 5 high 2500 us ch1 pin 27 high 1500 us"
expect "a servo's file reads back pin, pulse and limits" $S '^pin 27 us 1500 min 500 max 2500$'
pwm "four servos on PWM3's four channels; servo 2 with limits 1000..2000 at deg 45 is 1250 us" "HmNrfPwm3: period 20000 us; ch0 pin 5 high 1000 us ch1 pin 27 high 1500 us ch2 pin 26 high 1250 us ch3 pin 41 high 2500 us"
expect "a pulse below a servo's own lower limit is refused" $S '^servo-own-limit status 1$'
is "... and its file still reads 1250" SERVO2 "pin 26 us 1250 min 1000 max 2000"
# the ADC
is "1650 mV at P0.04 reads 1650" ADC4 1650
is "the battery behind its divider: 2050 mV at the pin is 4100" BAT 4100
is "the supply: 3300" VDD 3300
is "raw: the converter's number (1650 mV of 3600 in 12 bits)" RAW4 1877
expect "the settings read back as written" $S '^gain 1/4 ref vdd4 acq 40 bits 10 samples 4 raw off$'
is "gain 1/4, a quarter of the supply as reference, 10 bits, 4 samples: still 1650 mV" ADC4B 1650
grep -q 'HmNrfSaadc: input 3 gain field 2 ref field 1 tacq field 5 bits 10 oversample 2 -> 512' $M && ok "... and the converter was programmed so (gain, reference, 40 us, 10 bits, 4 samples with BURST)" || bad "the SAADC model did not see gain 1/4, vdd4, 40 us, 10 bits, oversample 2"
expect "a setting that is none is refused" $S '^adc-bad status 1$'
# /dev/random (soc/nrf52/rng.ad against Renode's RNG model)
expect "/dev has random" $S '^random$'
r1=$(after RND1); r2=$(after RND2)
[[ "$r1" =~ ^([0-9a-f]{2}\ ){15}[0-9a-f]{2}$ ]] && [[ "$r2" =~ ^([0-9a-f]{2}\ ){15}[0-9a-f]{2}$ ]] && [ "$r1" != "$r2" ] \
    && ok "/dev/random: two reads give 16 bytes each, different ($r1 / $r2)" || bad "/dev/random: '$r1' / '$r2'"
# SPI
grep -q 'HmNrfSpim: 4 bytes, 1000000 Hz, mode 0, msb, pins 14 13 15' $M && ok "SPI: x 9f 00 00 00 is one 4-byte transfer at 1 MHz, mode 0, on the header's pins" || bad "SPI: the first transfer"
expect "... and the device's answer is in ctl" $S '^rx ff c8 40 15$'
grep -q 'HmNrfSpim: 4 bytes, 2000000 Hz, mode 3, msb, pins 14 13 15' $M && ok "a write to data is one transfer; mode 3; 3 MHz wanted is 2 MHz" || bad "SPI: the data write (mode 3, 2 MHz, 4 bytes)"
expect "... what came back (the model inverts) is kept" $S '^rx 9e 9d 9c f5$'
expect "a read of data returns the kept bytes" $S '^0 1 4$|^ *0 +1 +4$'
expect "a read with nothing kept is a transfer of 'count' bytes" $S '^0 1 3$|^ *0 +[01] +3$'
expect "the bus's pins are refused to the gpio files" $S '^gpio-while-spi status 1$'
is "SPI loopback (MOSI wired to MISO): 8 bytes come back as sent" SPILOOP "rx 01 02 a5 5a ff 00 80 7f"
grep -q 'HmNrfSpim: 2 bytes, 2000000 Hz, mode 2, lsb, pins 14 13 15' $M && ok "... mode 2, LSB first, programmed as asked" || bad "SPI: mode 2 lsb not seen by the model"
is "... and come back in LSB order too" SPILSB "rx c3 3c"
grep -q 'HmNrfSpim: 256 bytes, 2000000 Hz, mode 0' $M && grep -q 'HmNrfSpim: 33 bytes, 2000000 Hz, mode 0' $M && ok "a 289-byte write is two DMA chunks, 256 + 33" || bad "SPI: the 289-byte write was not 256 + 33"
[ "$(after SPIBIG | tr -s ' ' | sed 's/^ //')" = "0 1 256" ] && ok "... the 256 bytes kept read back from data" || bad "SPI: the kept bytes: '$(after SPIBIG)'"
[ "$(sed -n '/^SPIBIG$/{n;n;p;}' $S | head -1 | tr -s ' ' | sed 's/^ //')" = "0 0 0" ] && ok "... equal to the first 256 sent" || bad "SPI: the kept 256 bytes differ from what was sent"
expect "... until 'off'" $S '^gpio-after-spi status 0$'
# the second UART
grep -q 'HmNrfUarte: BAUDRATE 0x00275000, TX pin 7, RX pin 8' $M && ok "UARTE1: 9600 baud on pins 7 and 8" || bad "UARTE1: the first set-up"
is "what is sent comes back (TX wired to RX in the model)" U1 hello-loop
expect "the counters: 11 in, 11 out, none dropped" $S '^rx 11 dropped 0 errors 0 tx 11$'
grep -q 'HmNrfUarte: BAUDRATE 0x01D60000' $M && ok "baud 115200 while on: restarted at the new rate" || bad "UARTE1: 115200"
is "41 bytes at 115200" U2 abcdefghijklmnopqrstuvwxyzabcdefghijklmn
is "71 bytes at 115200 with every interrupt 3 ms late: all there, in order" U3 abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-late
[ "$(sed -n '/^UARTLATE$/{n;n;p;}' $S | head -1 | sed 's/^rx [0-9]* //;s/ tx [0-9]*$//')" = "dropped 0 errors 0" ] && ok "... nothing dropped, no error" || bad "the late handler: '$(sed -n '/^UARTLATE$/{n;n;p;}' $S | head -1)'"
grep -q 'HmNrfUarte: BAUDRATE 0x10000000' $M && ok "1 Mbaud: restarted at the new rate" || bad "UARTE1: 1 Mbaud"
for k in S1 S2; do
    sed -n "/^$k\$/{n;p;n;p;}" $S > $B/$k.txt
    [ "$(sed -n 1p $B/$k.txt | tr -s ' ' | sed 's/^ //')" = "0 0 0" ] && [ "$(sed -n 2p $B/$k.txt | tr -s ' ' | sed 's/^ //')" = "1000 1000 3893" ] \
        && ok "$k: 3,893 bytes came back, every line equal to what was sent ($( [ $k = S1 ] && echo '115200, interrupts on time' || echo '1 Mbaud, every interrupt 1 ms late'))" \
        || bad "$k: what came back differs: $(tr '\n' '|' < $B/$k.txt)"
done
[ "$(sed -n '/^UARTSTRESS$/{n;n;p;}' $S | head -1 | sed 's/^rx [0-9]* //;s/ tx [0-9]*$//')" = "dropped 0 errors 0" ] && ok "the stress runs: nothing dropped, no error" || bad "the stress runs: '$(sed -n '/^UARTSTRESS$/{n;n;p;}' $S | head -1)'"
past=$(sed -n '/^UARTPAST$/{n;n;p;}' $S | head -1)
[[ "$past" =~ ^rx\ ([0-9]+)\ dropped\ ([0-9]+)\ errors\ ([0-9]+)\ tx\ ([0-9]+)$ ]] && [ "${BASH_REMATCH[2]}" -gt 0 ] && [ "${BASH_REMATCH[3]}" -ge 1 ] \
    && [ $(( BASH_REMATCH[1] + BASH_REMATCH[2] )) = "${BASH_REMATCH[4]}" ] \
    && ok "past the limit (every interrupt 5 ms late at 1 Mbaud): bytes are lost and every one is accounted for: received + dropped = sent ($past)" \
    || bad "past the limit: the loss was not reported ('$past')"
expect "a rate the UARTE has not is refused" $S '^uart-baud status 1$'
expect "writing to the port when it is off is an error" $S '^uart-off status 1$'
# the walkthrough
expect "walkthrough: it waited for the switch, ran, and stopped on the bumper" $S '^BUMP$'
pwm "walkthrough: 1650 mV at A0 put servo 0 at 90 degrees (1500 us)" "HmNrfPwm3: period 20000 us; ch0 pin 5 high 1500 us"
[ "$(after WALK)" = "pin off us 0 min 500 max 2500" ] && ok "walkthrough: the servo was let go at the end" || bad "walkthrough: after the loop servo 0 reads '$(after WALK)'"
[ "$(grep -c 'Terminated\|Killed\|^\[[0-9]*\][+-]* *\(Done\|Terminated\|Killed\)' $S)" -ge 2 ] && ok "readers waiting for a pin change and for a byte were ended by kill" || bad "a waiting reader was not ended by kill"
echo "[renode-robot] $fails failures"
exit $fails
