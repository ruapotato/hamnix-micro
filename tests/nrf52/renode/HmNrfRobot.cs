// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// Models for Renode, which has none, of four nRF52840 peripherals, so that
// the Feather image's drivers for them run in tests/nrf52/renode_robot.sh:
//
//   HmNrfPwm        a PWM unit (soc/nrf52/pwm.ad)
//   HmNrfSaadc      the SAADC (soc/nrf52/saadc.ad)
//   HmNrfSpim       an SPI master with a device on the bus (soc/nrf52/spim.ad)
//   HmNrfUarteLoop  a UARTE whose TX pin is wired to its RX pin
//                   (soc/nrf52/uarte1.ad)
//
// These are MY READING of Nordic's product specification, the same reading
// as the drivers': a test that passes here shows that the driver does what
// its author thinks the chip wants, not that the chip agrees.  Nothing
// takes time except where noted.  Each model checks the rules it knows and
// logs "RULE" for a broken one (the script fails on that word); what a
// driver programs is logged as a line the script compares.
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    // One PWM unit.  At every SEQSTART[0] the four compare values are read
    // from RAM and the outputs are logged in microseconds:
    //   HmNrfPwm0: period 1000 us; ch0 pin 47 high 250 us
    public class HmNrfPwm : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfPwm(IMachine machine, int unit)
        {
            this.machine = machine; this.unit = unit;
            Reset();
        }

        public void Reset()
        {
            enable = 0; mode = 0; top = 0x3FF; prescaler = 0; decoder = 0; loop = 0; stopped = 0;
            ptr = 0; cnt = 0; refresh = 1; enddelay = 0;
            for(var i = 0; i < 4; i++) psel[i] = 0xFFFFFFFF;
        }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x104) return stopped;
            if(offset == 0x500) return enable;
            if(offset == 0x504) return mode;
            if(offset == 0x508) return top;
            if(offset == 0x50C) return prescaler;
            if(offset == 0x510) return decoder;
            if(offset == 0x514) return loop;
            if(offset == 0x520) return ptr;
            if(offset == 0x524) return cnt;
            if(offset == 0x528) return refresh;
            if(offset == 0x52C) return enddelay;
            if(offset >= 0x560 && offset < 0x570) return psel[(offset - 0x560) / 4];
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x004) { if(value != 0) { stopped = 1; this.Log(LogLevel.Info, "HmNrfPwm{0}: stopped", unit); } }
            else if(offset == 0x008) { if(value != 0) Start(); }
            else if(offset == 0x104) stopped = value;
            else if(offset == 0x500)
            {
                enable = value & 1;
                if(enable == 0) this.Log(LogLevel.Info, "HmNrfPwm{0}: disabled", unit);
            }
            else if(offset == 0x504) mode = value;
            else if(offset == 0x508) top = value & 0x7FFF;
            else if(offset == 0x50C) prescaler = value & 7;
            else if(offset == 0x510) decoder = value;
            else if(offset == 0x514) loop = value;
            else if(offset == 0x520) ptr = value;
            else if(offset == 0x524) cnt = value;
            else if(offset == 0x528) refresh = value;
            else if(offset == 0x52C) enddelay = value;
            else if(offset >= 0x560 && offset < 0x570)
            {
                if(enable != 0) Rule("PSEL.OUT written while the unit is enabled");
                psel[(offset - 0x560) / 4] = value;
            }
        }

        public long Size { get { return 0x1000; } }

        private void Start()
        {
            if(enable == 0) { Rule("SEQSTART while disabled"); return; }
            if((decoder & 3) != 2) Rule("the decoder is not in Individual load mode");
            if(cnt != 4) Rule("SEQ[0].CNT is not 4");
            if(ptr < 0x20000000 || ptr >= 0x20040000) { Rule("SEQ[0].PTR is not in RAM"); return; }
            if(mode != 0) Rule("not the up counter");
            if(top < 3) Rule("COUNTERTOP below 3");
            var bus = machine.GetSystemBus(this);
            var s = String.Format("HmNrfPwm{0}: period {1} us;", unit, ((ulong)top << (int)prescaler) / 16);
            for(var c = 0; c < 4; c++)
            {
                if((psel[c] & 0x80000000) != 0) continue;
                var v = bus.ReadWord(ptr + (ulong)c * 2);
                if((v & 0x8000) == 0) Rule("a compare value without the polarity bit");
                var ticks = (uint)(v & 0x7FFF);
                if(ticks > top) ticks = top;
                s += String.Format(" ch{0} pin {1} high {2} us", c, psel[c] & 0x3F, ((ulong)ticks << (int)prescaler) / 16);
            }
            this.Log(LogLevel.Info, "{0}", s);
        }

        private void Rule(string what) { this.Log(LogLevel.Error, "HmNrfPwm{0}: RULE {1}", unit, what); }

        private readonly IMachine machine;
        private readonly int unit;
        private uint enable, mode, top, prescaler, decoder, loop, stopped, ptr, cnt, refresh, enddelay;
        private readonly uint[] psel = new uint[4];
    }

    // The SAADC.  The voltage at an input is what the monitor set:
    //   sysbus.saadc SetMillivolts 2 1650      (AIN2)
    //   sysbus.saadc Vdd 3300
    // A conversion gives round(mV * gain / reference * 2^bits), clipped to
    // the range.  The gain and reference tables are the product
    // specification's.
    public class HmNrfSaadc : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfSaadc(IMachine machine)
        {
            this.machine = machine;
            Vdd = 3300;
            Reset();
        }

        public void Reset()
        {
            enable = 0; started = false; evStarted = evEnd = evCal = evStopped = 0;
            pselp = 0; pseln = 0; config = 0x00020000; resolution = 1; oversample = 0; ptr = 0; maxcnt = 0;
        }

        public void SetMillivolts(int ain, int mv) { if(ain >= 0 && ain < 8) input[ain] = mv; }
        public int Vdd { get; set; }
        public ulong Conversions { get; private set; }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x100) return evStarted;
            if(offset == 0x104) return evEnd;
            if(offset == 0x110) return evCal;
            if(offset == 0x114) return evStopped;
            if(offset == 0x500) return enable;
            if(offset == 0x510) return pselp;
            if(offset == 0x514) return pseln;
            if(offset == 0x518) return config;
            if(offset == 0x5F0) return resolution;
            if(offset == 0x5F4) return oversample;
            if(offset == 0x62C) return ptr;
            if(offset == 0x630) return maxcnt;
            if(offset == 0x634) return 1;
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x000) { if(value != 0) { if(enable == 0) Rule("START while disabled"); started = true; evStarted = 1; } }
            else if(offset == 0x004) { if(value != 0) Sample(); }
            else if(offset == 0x008) { if(value != 0) { started = false; evStopped = 1; } }
            else if(offset == 0x00C) { if(value != 0) { if(enable == 0) Rule("CALIBRATEOFFSET while disabled"); started = true; evCal = 1; } }
            else if(offset == 0x100) evStarted = value;
            else if(offset == 0x104) evEnd = value;
            else if(offset == 0x110) evCal = value;
            else if(offset == 0x114) evStopped = value;
            else if(offset == 0x500) { enable = value & 1; if(enable == 0 && started) Rule("disabled without STOP"); }
            else if(offset == 0x510) pselp = value;
            else if(offset == 0x514) pseln = value;
            else if(offset == 0x518) config = value;
            else if(offset == 0x5F0) resolution = value & 7;
            else if(offset == 0x5F4) oversample = value & 15;
            else if(offset == 0x62C) ptr = value;
            else if(offset == 0x630) maxcnt = value;
        }

        public long Size { get { return 0x1000; } }

        private void Sample()
        {
            if(enable == 0 || !started) { Rule("SAMPLE without ENABLE and START"); return; }
            if(ptr < 0x20000000 || ptr >= 0x20040000 || maxcnt != 1) { Rule("RESULT.PTR not in RAM, or MAXCNT not 1"); return; }
            if(pselp == 0 || pselp > 9) { Rule("no input selected"); return; }
            if(pseln != 0 || ((config >> 20) & 1) != 0) Rule("not single-ended");
            if(oversample != 0 && ((config >> 24) & 1) == 0) Rule("oversampling without BURST");
            double mv = pselp == 9 ? Vdd : input[pselp - 1];
            double[] gain = { 1.0 / 6, 1.0 / 5, 1.0 / 4, 1.0 / 3, 1.0 / 2, 1, 2, 4 };
            double reference = ((config >> 12) & 1) != 0 ? Vdd / 4.0 : 600;
            var bits = 8 + 2 * (int)(resolution & 3);
            var raw = (long)Math.Round(mv * gain[(config >> 8) & 7] / reference * (1 << bits));
            if(raw < 0) raw = 0;
            if(raw > (1 << bits) - 1) raw = (1 << bits) - 1;
            machine.GetSystemBus(this).WriteWord(ptr, (ushort)raw);
            Conversions++;
            evEnd = 1;
            this.Log(LogLevel.Info, "HmNrfSaadc: input {0} gain field {1} ref field {2} tacq field {3} bits {4} oversample {5} -> {6}",
                     pselp, (config >> 8) & 7, (config >> 12) & 1, (config >> 16) & 7, bits, oversample, raw);
        }

        private void Rule(string what) { this.Log(LogLevel.Error, "HmNrfSaadc: RULE {0}", what); }

        private readonly IMachine machine;
        private readonly int[] input = new int[8];
        private uint enable, evStarted, evEnd, evCal, evStopped, pselp, pseln, config, resolution, oversample, ptr, maxcnt;
        private bool started;
    }

    // An SPI master and the device on its bus.  The device: a transfer whose
    // first byte is 0x9F is answered like a flash chip's "read id"
    // (FF C8 40 15, then FF); any other transfer gets every byte back
    // inverted (so that the test sees that bytes went out and came in, in
    // order).  Each transfer is logged:
    //   HmNrfSpim: 4 bytes, 1000000 Hz, mode 0, msb, pins 14 13 15
    public class HmNrfSpim : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfSpim(IMachine machine)
        {
            this.machine = machine;
            Reset();
        }

        public void Reset()
        {
            enable = 0; end = 0; stopped = 0; freq = 0x04000000; config = 0; orc = 0;
            sck = mosi = miso = 0xFFFFFFFF; rxp = txp = rxn = txn = 0;
        }

        public ulong Transfers { get; private set; }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x104) return stopped;
            if(offset == 0x118) return end;
            if(offset == 0x500) return enable;
            if(offset == 0x508) return sck;
            if(offset == 0x50C) return mosi;
            if(offset == 0x510) return miso;
            if(offset == 0x524) return freq;
            if(offset == 0x534) return rxp;
            if(offset == 0x538) return rxn;
            if(offset == 0x53C) return rxn;
            if(offset == 0x544) return txp;
            if(offset == 0x548) return txn;
            if(offset == 0x54C) return txn;
            if(offset == 0x554) return config;
            if(offset == 0x5C0) return orc;
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x010) { if(value != 0) Transfer(); }
            else if(offset == 0x014) { if(value != 0) stopped = 1; }
            else if(offset == 0x104) stopped = value;
            else if(offset == 0x118) end = value;
            else if(offset == 0x500) enable = value & 15;
            else if(offset == 0x508) { if(enable != 0) Rule("PSEL written while enabled"); sck = value; }
            else if(offset == 0x50C) { if(enable != 0) Rule("PSEL written while enabled"); mosi = value; }
            else if(offset == 0x510) { if(enable != 0) Rule("PSEL written while enabled"); miso = value; }
            else if(offset == 0x524) freq = value;
            else if(offset == 0x534) rxp = value;
            else if(offset == 0x538) rxn = value & 0xFFFF;
            else if(offset == 0x544) txp = value;
            else if(offset == 0x548) txn = value & 0xFFFF;
            else if(offset == 0x554) config = value & 7;
            else if(offset == 0x5C0) orc = value & 0xFF;
        }

        public long Size { get { return 0x1000; } }

        private void Transfer()
        {
            if(enable != 7) { Rule("START while not enabled as SPIM"); return; }
            if(((sck | mosi | miso) & 0x80000000) != 0) Rule("a pin is not connected");
            if(txn == 0 || txn != rxn) Rule("TXD.MAXCNT and RXD.MAXCNT differ, or are 0");
            if(txp < 0x20000000 || txp >= 0x20040000 || rxp < 0x20000000 || rxp >= 0x20040000) { Rule("a buffer is not in RAM"); return; }
            long hz = 0;
            switch(freq)
            {
                case 0x02000000: hz = 125000; break;
                case 0x04000000: hz = 250000; break;
                case 0x08000000: hz = 500000; break;
                case 0x10000000: hz = 1000000; break;
                case 0x20000000: hz = 2000000; break;
                case 0x40000000: hz = 4000000; break;
                case 0x80000000: hz = 8000000; break;
                default: Rule("FREQUENCY is none of the seven values"); break;
            }
            var bus = machine.GetSystemBus(this);
            var tx = bus.ReadBytes(txp, (int)txn);
            var rx = new byte[rxn];
            for(var i = 0; i < rx.Length; i++)
            {
                if(tx.Length > 0 && tx[0] == 0x9F)
                {
                    byte[] id = { 0xFF, 0xC8, 0x40, 0x15 };
                    rx[i] = i < id.Length ? id[i] : (byte)0xFF;
                }
                else
                {
                    rx[i] = (byte)(i < tx.Length ? tx[i] ^ 0xFF : 0xFF);
                }
            }
            bus.WriteBytes(rx, rxp);
            Transfers++;
            end = 1;
            this.Log(LogLevel.Info, "HmNrfSpim: {0} bytes, {1} Hz, mode {2}, {3}, pins {4} {5} {6}", txn, hz,
                     ((config >> 1) & 1) | (((config >> 2) & 1) << 1), (config & 1) != 0 ? "lsb" : "msb", sck & 0x3F, mosi & 0x3F, miso & 0x3F);
        }

        private void Rule(string what) { this.Log(LogLevel.Error, "HmNrfSpim: RULE {0}", what); }

        private readonly IMachine machine;
        private uint enable, end, stopped, freq, config, orc, sck, mosi, miso, rxp, txp, rxn, txn;
    }

    // A UARTE with TX wired to RX.  Every byte sent is received.  A received
    // byte is put into the receive buffer and ENDRX raised; the next one
    // follows 100 us after the driver has cleared ENDRX (the short ENDRX ->
    // STARTRX starts the next reception), so that no byte is overwritten
    // here: what a late handler loses on the chip is NOT modelled.  With `Late` set true by the monitor two bytes arrive before
    // the interrupt is raised, as when the handler was held off: the second
    // overwrites the first in the one-byte buffer and the overrun is
    // reported.
    public class HmNrfUarteLoop : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfUarteLoop(IMachine machine)
        {
            this.machine = machine;
            IRQ = new GPIO();
            Reset();
        }

        public void Reset()
        {
            enable = 0; endrx = endtx = error = rxto = txstopped = 0; shorts = 0; inten = 0; errorsrc = 0;
            txd = rxd = 0xFFFFFFFF; baud = 0; rxp = txp = rxn = txn = 0; config = 0; rxOn = false;
            queue.Clear();
            IRQ.Unset();
        }

        public GPIO IRQ { get; private set; }
        public bool Late { get; set; }
        public ulong Sent { get; private set; }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x110) return endrx;
            if(offset == 0x120) return endtx;
            if(offset == 0x124) return error;
            if(offset == 0x144) return rxto;
            if(offset == 0x158) return txstopped;
            if(offset == 0x200) return shorts;
            if(offset == 0x304 || offset == 0x308) return inten;
            if(offset == 0x480) return errorsrc;
            if(offset == 0x500) return enable;
            if(offset == 0x50C) return txd;
            if(offset == 0x514) return rxd;
            if(offset == 0x524) return baud;
            if(offset == 0x534) return rxp;
            if(offset == 0x538) return rxn;
            if(offset == 0x53C) return 1;
            if(offset == 0x544) return txp;
            if(offset == 0x548) return txn;
            if(offset == 0x56C) return config;
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x000) { if(value != 0) { if(enable != 8) Rule("STARTRX while not enabled"); rxOn = true; Deliver(); } }
            else if(offset == 0x004) { if(value != 0) { rxOn = false; rxto = 1; } }
            else if(offset == 0x008) { if(value != 0) Send(); }
            else if(offset == 0x00C) { if(value != 0) txstopped = 1; }
            else if(offset == 0x110)
            {
                endrx = value;
                // the next byte is a character time away, not there at once
                if(value == 0 && queue.Count > 0) machine.ScheduleAction(Antmicro.Renode.Time.TimeInterval.FromMicroseconds(100), _ => { Deliver(); Update(); });
            }
            else if(offset == 0x120) endtx = value;
            else if(offset == 0x124) error = value;
            else if(offset == 0x144) rxto = value;
            else if(offset == 0x158) txstopped = value;
            else if(offset == 0x200) shorts = value;
            else if(offset == 0x304) inten |= value;
            else if(offset == 0x308) inten &= ~value;
            else if(offset == 0x480) errorsrc &= ~value;
            else if(offset == 0x500) { enable = value & 15; if(enable == 0) { rxOn = false; queue.Clear(); } }
            else if(offset == 0x50C) txd = value;
            else if(offset == 0x514) rxd = value;
            else if(offset == 0x524)
            {
                baud = value;
                this.Log(LogLevel.Info, "HmNrfUarteLoop: BAUDRATE 0x{0:X8}, TX pin {1}, RX pin {2}", value, txd & 0x3F, rxd & 0x3F);
            }
            else if(offset == 0x534) rxp = value;
            else if(offset == 0x538) rxn = value;
            else if(offset == 0x544) txp = value;
            else if(offset == 0x548) txn = value;
            else if(offset == 0x56C) config = value;
            Update();
        }

        public long Size { get { return 0x1000; } }

        private void Send()
        {
            if(enable != 8) { Rule("STARTTX while not enabled"); return; }
            if(txp < 0x20000000 || txp >= 0x20040000) { Rule("TXD.PTR is not in RAM"); return; }
            if((txd & 0x80000000) != 0) Rule("no TX pin");
            foreach(var b in machine.GetSystemBus(this).ReadBytes(txp, (int)txn)) queue.Enqueue(b);
            Sent += txn;
            endtx = 1;
            Deliver();
        }

        private void Deliver()
        {
            if(!rxOn || endrx != 0 || queue.Count == 0) return;
            if(rxp < 0x20000000 || rxp >= 0x20040000 || rxn != 1) { Rule("RXD.PTR not in RAM, or MAXCNT not 1"); return; }
            var bus = machine.GetSystemBus(this);
            bus.WriteByte(rxp, queue.Dequeue());
            if(Late && queue.Count > 0)
            {
                bus.WriteByte(rxp, queue.Dequeue());   // the handler was late: the next byte is in the buffer already
                errorsrc |= 1; error = 1;
            }
            endrx = 1;
            if((shorts & 0x20) == 0) rxOn = false;
        }

        private void Update()
        {
            IRQ.Set(((endrx != 0) && (inten & 0x10) != 0) || ((error != 0) && (inten & 0x200) != 0));
        }

        private void Rule(string what) { this.Log(LogLevel.Error, "HmNrfUarteLoop: RULE {0}", what); }

        private readonly IMachine machine;
        private readonly Queue<byte> queue = new Queue<byte>();
        private uint enable, endrx, endtx, error, rxto, txstopped, shorts, inten, errorsrc, txd, rxd, baud, rxp, txp, rxn, txn, config;
        private bool rxOn;
    }
}
