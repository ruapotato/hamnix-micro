// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// A model, for Renode (which has none), of the nRF52840's TWIM (I2C master
// with EasyDMA) and of two devices on its bus, so that soc/nrf52/twim.ad,
// /dev/i2c/0 and the CardKB driver run in tests/nrf52/renode_robot.sh:
//
//   0x5F  a CardKB: a read gives the code of the key pressed since the last
//         read, or 0; further bytes of the same read are 0xFF (its firmware
//         answers one byte); writes are acknowledged and ignored.  Keys are
//         queued from the monitor:
//             sysbus.twim0 CardKbType "echo hi"       printable text
//             sysbus.twim0 CardKbKey 13               one code (13 Enter)
//             sysbus.twim0 CardKbPresent false        unplugged: NACK
//   0x50  a 256-byte memory (as a 24C02): the first byte written after a
//         START is the address pointer, later ones are stored there; a read
//         returns bytes from the pointer on.
//   anything else: the address is not acknowledged (ERRORSRC.ANACK).
//
// MY READING of Nordic's product specification (TWIM chapter, "Master write
// sequence", "Master read sequence", "Error handling"), the same reading as
// the driver's:
//   * STARTTX / STARTRX start a transfer of TXD/RXD.MAXCNT bytes to ADDRESS
//     from/to RAM; the bus takes time: 9 bit times a byte (address byte
//     included) at FREQUENCY, plus one for START and STOP;
//   * at the end LASTTX / LASTRX; with the LASTTX_STOP / LASTRX_STOP short a
//     STOP follows and STOPPED; without it the master holds the bus until
//     STOP, or STARTRX after a write (a repeated START: LASTTX_STARTRX);
//   * a NACK raises ERROR with ERRORSRC.ANACK or DNACK and the master holds
//     the bus until software triggers STOP, which ends in STOPPED;
//   * ERRORSRC bits are cleared by writing 1.
// Broken rules are logged with "RULE" (the script fails on the word): a
// START while a transfer is under way or the bus is held after an error,
// a buffer not in RAM (EasyDMA reads only RAM), PSEL written while enabled,
// a START while not enabled, a FREQUENCY that is none of the three.
// Every transfer to 0x50 or other addresses is logged; CardKB reads only
// when they return a key (the driver polls it every 20 ms), its NACKs never.
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    public class HmNrfTwim : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfTwim(IMachine machine)
        {
            this.machine = machine;
            bus = new LimitTimer(machine.ClockSource, 1000000, this, "twimbus", limit: 100,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.OneShot, eventEnabled: true);
            bus.LimitReached += Finish;
            CardKbPresent = true;
            Reset();
        }

        public void Reset()
        {
            lock(sync)
            {
                enable = 0; shorts = 0; errorsrc = 0; freq = 0x04000000; address = 0;
                scl = sda = 0xFFFFFFFF; rxp = rxn = rxa = txp = txn = txa = 0;
                evStopped = evError = evLastRx = evLastTx = evTxStarted = evRxStarted = 0;
                state = State.Idle; bus.Enabled = false;
            }
        }

        // ---- the monitor's side -------------------------------------------
        public bool CardKbPresent { get; set; }
        public void CardKbKey(int code) { lock(sync) keys.Enqueue((byte)code); }
        public void CardKbType(string text) { lock(sync) foreach(var c in text) keys.Enqueue((byte)c); }
        public int CardKbQueued { get { lock(sync) return keys.Count; } }
        public ulong CardKbReads { get; private set; }
        public ulong Transfers { get; private set; }
        public ulong Nacks { get; private set; }
        public byte Memory(int at) { return mem[at & 255]; }

        // ---- registers -----------------------------------------------------
        public uint ReadDoubleWord(long offset)
        {
            lock(sync)
            {
                switch(offset)
                {
                    case 0x104: return evStopped;
                    case 0x124: return evError;
                    case 0x14C: return evRxStarted;
                    case 0x150: return evTxStarted;
                    case 0x15C: return evLastRx;
                    case 0x160: return evLastTx;
                    case 0x200: return shorts;
                    case 0x4C4: return errorsrc;
                    case 0x500: return enable;
                    case 0x508: return scl;
                    case 0x50C: return sda;
                    case 0x524: return freq;
                    case 0x534: return rxp;
                    case 0x538: return rxn;
                    case 0x53C: return rxa;
                    case 0x544: return txp;
                    case 0x548: return txn;
                    case 0x54C: return txa;
                    case 0x588: return address;
                }
                return 0;
            }
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            lock(sync)
            {
                switch(offset)
                {
                    case 0x000: if(value != 0) Start(true); break;
                    case 0x008: if(value != 0) Start(false); break;
                    case 0x014: if(value != 0) Stop(); break;
                    case 0x01C: case 0x020: break;                  // SUSPEND, RESUME: not used here
                    case 0x104: evStopped = value & 1; break;
                    case 0x124: evError = value & 1; break;
                    case 0x14C: evRxStarted = value & 1; break;
                    case 0x150: evTxStarted = value & 1; break;
                    case 0x15C: evLastRx = value & 1; break;
                    case 0x160: evLastTx = value & 1; break;
                    case 0x200: shorts = value & 0x1780; break;
                    case 0x4C4: errorsrc &= ~(value & 7); break;
                    case 0x500: enable = value & 15; break;
                    case 0x508: if(enable != 0) Rule("PSEL.SCL written while enabled"); scl = value; break;
                    case 0x50C: if(enable != 0) Rule("PSEL.SDA written while enabled"); sda = value; break;
                    case 0x524: freq = value; break;
                    case 0x534: rxp = value; break;
                    case 0x538: rxn = value & 0xFFFF; break;
                    case 0x544: txp = value; break;
                    case 0x548: txn = value & 0xFFFF; break;
                    case 0x588: address = value & 0x7F; break;
                }
            }
        }

        public long Size { get { return 0x1000; } }

        // ---- the bus ---------------------------------------------------------
        private enum State { Idle, Busy, Held, ErrorHeld }

        private void Start(bool rx)
        {
            var what = rx ? "STARTRX" : "STARTTX";
            if(enable != 6) { Rule(what + " while not enabled as TWIM"); return; }
            if(state == State.Busy) { Rule(what + " while a transfer is under way"); return; }
            if(state == State.ErrorHeld) { Rule(what + " after an error, before STOP"); return; }
            if(((scl | sda) & 0x80000000) != 0) Rule("a pin is not connected");
            long hz = freq == 0x01980000 ? 100000 : freq == 0x04000000 ? 250000 : freq == 0x06400000 ? 400000 : 0;
            if(hz == 0) { Rule("FREQUENCY is none of K100, K250, K400"); hz = 100000; }
            var p = rx ? rxp : txp;
            var n = rx ? rxn : txn;
            if(n == 0) { Rule(what + " with MAXCNT 0"); return; }
            if(p < 0x20000000 || p + n > 0x20040000) { Rule((rx ? "RXD" : "TXD") + ".PTR is not in RAM"); return; }
            var repeated = state == State.Held;
            curRx = rx; curAddr = address; curN = n; curPtr = p;
            if(rx) { evRxStarted = 1; rxa = 0; } else { evTxStarted = 1; txa = 0; }
            state = State.Busy;
            // address byte + n bytes, 9 bit times each, + START/STOP
            bus.Limit = (ulong)(((n + 1) * 9 + 2) * 1000000L / hz);
            bus.Value = 0;
            bus.Enabled = true;
            if(repeated) curFirst = false;            // a repeated START keeps the memory's pointer
            else curFirst = true;
        }

        private void Finish()
        {
            lock(sync)
            {
                bus.Enabled = false;
                if(state != State.Busy) return;
                Transfers++;
                var sysbus = machine.GetSystemBus(this);
                bool present = (curAddr == 0x5F && CardKbPresent) || curAddr == 0x50;
                if(!present)
                {
                    errorsrc |= 2; evError = 1; Nacks++; state = State.ErrorHeld;
                    if(curAddr != 0x5F)             // (an unplugged CardKB: a NACK every poll, not logged)
                        this.Log(LogLevel.Info, "HmNrfTwim: {0} 0x{1:X2}: address not acknowledged", curRx ? "read" : "write", curAddr);
                    return;
                }
                if(curRx)
                {
                    var data = new byte[curN];
                    for(var i = 0; i < data.Length; i++) data[i] = ReadByte(i);
                    sysbus.WriteBytes(data, curPtr);
                    rxa = curN; evLastRx = 1;
                    if(curAddr != 0x5F || data[0] != 0)
                        this.Log(LogLevel.Info, "HmNrfTwim: read 0x{0:X2} {1} bytes:{2}", curAddr, curN, Hex(data));
                    if((shorts & 0x1000) != 0) { evStopped = 1; state = State.Idle; }
                    else if((shorts & 0x400) != 0) { Rule("LASTRX_STARTTX is not modelled"); state = State.Held; }
                    else state = State.Held;
                }
                else
                {
                    var data = sysbus.ReadBytes(curPtr, (int)curN);
                    for(var i = 0; i < data.Length; i++) WriteByte(data[i]);
                    txa = curN; evLastTx = 1;
                    this.Log(LogLevel.Info, "HmNrfTwim: write 0x{0:X2} {1} bytes:{2}", curAddr, curN, Hex(data));
                    if((shorts & 0x200) != 0) { evStopped = 1; state = State.Idle; }
                    else if((shorts & 0x80) != 0) { state = State.Held; Start(true); }
                    else state = State.Held;
                }
            }
        }

        private void Stop()
        {
            if(state == State.Busy)
            {
                // a STOP in the middle of a byte: the master finishes it and stops
                bus.Enabled = false;
                this.Log(LogLevel.Info, "HmNrfTwim: STOP during a transfer to 0x{0:X2}", curAddr);
            }
            state = State.Idle;
            evStopped = 1;
        }

        private byte ReadByte(int i)
        {
            if(curAddr == 0x5F)
            {
                if(i > 0) return 0xFF;
                CardKbReads++;
                return keys.Count > 0 ? keys.Dequeue() : (byte)0;
            }
            return mem[ptr++ & 255];
        }

        private void WriteByte(byte b)
        {
            if(curAddr != 0x50) return;
            if(curFirst) { ptr = b; curFirst = false; }
            else mem[ptr++ & 255] = b;
        }

        private static string Hex(byte[] d)
        {
            var s = "";
            foreach(var b in d) s += String.Format(" {0:x2}", b);
            return s;
        }

        private void Rule(string what) { this.Log(LogLevel.Error, "HmNrfTwim: RULE {0}", what); }

        private readonly IMachine machine;
        private readonly LimitTimer bus;
        private readonly object sync = new object();
        private readonly Queue<byte> keys = new Queue<byte>();
        private readonly byte[] mem = new byte[256];
        private int ptr;
        private bool curRx, curFirst;
        private uint curAddr, curN, curPtr;
        private State state;
        private uint enable, shorts, errorsrc, freq, address, scl, sda, rxp, rxn, rxa, txp, txn, txa;
        private uint evStopped, evError, evLastRx, evLastTx, evTxStarted, evRxStarted;
    }
}
