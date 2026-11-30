// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// A model of the nRF52840's UARTE for Renode, loaded by the test scripts
// (tests/nrf52/renode_*.sh: `include @.../HmNrfUarte.cs`) in place of
// Renode's own UART.NRF52840_UART.
//
// Why not Renode's: its UARTE has no ENDRX-STARTRX shortcut, takes RXD.PTR
// when it is written rather than at STARTRX, keeps RXD.AMOUNT current while
// a transfer runs, queues received bytes without limit and delivers them
// without regard to the baud rate.  A driver that needs what the chip does
// (soc/nrf52/uarte.ad: a long DMA buffer, the next one pre-loaded, bytes
// counted by a TIMER through PPI) cannot run on it, and one that depends on
// what the chip does NOT do would pass.
//
// This is MY READING of Nordic's product specification (UARTE: "reception",
// "transmission", "error conditions"), not the chip and not Nordic's code.
// The same reading, in Adder, is tests/nrf52/models/uarte_model.ad; the two
// are kept in step by hand.  What is modelled:
//   * STARTRX latches RXD.PTR and RXD.MAXCNT (they are double-buffered: the
//     registers may be rewritten after RXSTARTED for the transfer after
//     this one) and raises RXSTARTED;
//   * a received byte raises RXDRDY; while a transfer runs it goes to RAM,
//     and the transfer ends with ENDRX when MAXCNT bytes are there;
//     RXD.AMOUNT changes only then;
//   * SHORTS.ENDRX_STARTRX starts the next transfer in the same instant;
//   * with no transfer running a byte waits in a FIFO of `fifoDepth` bytes;
//     one that finds it full is lost: ERRORSRC.OVERRUN and the ERROR event
//     (and, as the worst case for a driver that counts them, RXDRDY too);
//     the receiver goes on;
//   * STOPRX ends the transfer (ENDRX with what there is, then RXTO);
//   * events are bits that stay set until 0 is written; the interrupt line
//     is (events AND INTEN) != 0; every event is offered to PPI (HmNrfPpi
//     below);
//   * bytes from the host arrive ONE PER CHARACTER TIME of virtual time
//     (87 us at 115200 baud), whatever the host wrote at once;
//   * transmission: TXD.MAXCNT bytes from TXD.PTR, ENDTX at once (no time).
// The file also holds the two things the driver counts received bytes
// with, as far as it uses them: HmNrfPpi (the programmable channels: an
// event's address, a task's address, CHEN) and HmNrfCounter (a TIMER in
// counter mode: START, STOP, COUNT, CLEAR, CAPTURE[n], CC[n]).  Renode has
// models of both, and they were tried first: its PPI passes an event on at
// a later point of emulated time, so the count of a byte arrived after the
// byte was in RAM and its interrupt had been served.  On the chip PPI takes
// one or two periods of the 16 MHz clock.  Here the task is triggered in
// the same instant as the event, before the byte is written to RAM.
//
// With XonXoff set (`sysbus.uart0 XonXoff true`) the model also plays a terminal that honours flow control
// (`picocom --flow x`): after the board sends XOFF (0x13) the host's bytes
// stop after `xoffLag` more (a USB adapter's buffer), until XON (0x11);
// the two bytes are not passed on to the host.  Off for a 9P session, where
// 0x13 is data.
// With IrqDelayMicroseconds set, every interrupt of the UARTE reaches the
// processor that much late (tests/nrf52/renode_9p.sh runs the 9P session a
// second time that way, 20 ms late).
// With Loopback set the UARTE's TX is wired to its own RX: what it sends
// arrives one character time later, the character time following the
// BAUDRATE register (UARTE1 in tests/nrf52/renode_robot.sh).
// Not modelled: pins, RTS/CTS, parity, the baud rate register (except in
// loopback), break.
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.Miscellaneous;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.UART
{
    public class HmNrfUarte : UARTBase, IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfUarte(IMachine machine, ulong address, HmNrfPpi ppi = null, uint xoffLag = 16, uint fifoDepth = 5, uint charMicroseconds = 87) : base(machine)
        {
            this.machine = machine;
            this.address = address;
            this.ppi = ppi;
            this.xoffLag = xoffLag;
            this.fifoDepth = fifoDepth;
            IRQ = new GPIO();
            pace = new LimitTimer(machine.ClockSource, 1000000, this, "rxpace", limit: charMicroseconds,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.Periodic, eventEnabled: true);
            pace.LimitReached += Feed;
            late = new LimitTimer(machine.ClockSource, 1000000, this, "irqlate", limit: 1000,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.OneShot, eventEnabled: true);
            late.LimitReached += LateIrq;
            Reset();
        }

        public override void Reset()
        {
            lock(sync)
            {
                events = 0; inten = 0; shorts = 0; errorsrc = 0; enable = 0;
                rxActive = false; rxPtr = 0; rxMax = 0; rxCount = 0; rxAmount = 0;
                rxPtrReg = 0; rxMaxReg = 0; txPtrReg = 0; txMaxReg = 0; txAmount = 0;
                fifo.Clear(); host.Clear(); paused = false; lagLeft = 0;
                Lost = 0; Received = 0; Sent = 0;
                pace.Enabled = false;
                late.Enabled = false;
            }
            IRQ.Unset();
        }

        // ---- the host's side -------------------------------------------------
        public override void WriteChar(byte value)
        {
            lock(sync)
            {
                host.Enqueue(value);
                pace.Enabled = true;
            }
        }

        private void Feed()
        {
            byte b;
            lock(sync)
            {
                if(host.Count == 0)
                {
                    pace.Enabled = false;
                    return;
                }
                if(paused)
                {
                    if(lagLeft == 0)
                    {
                        return;                 // the sender is held off; the timer keeps looking
                    }
                    lagLeft--;
                }
                b = host.Dequeue();
                ByteArrives(b);
            }
            UpdateIrq();
        }

        // ---- reception ---------------------------------------------------------
        private void ByteArrives(byte b)
        {
            if(enable != 8)
            {
                return;
            }
            Received++;
            if(rxActive)
            {
                Raise(EvRxdrdy);
                ToBuffer(b);
                return;
            }
            if(fifo.Count >= fifoDepth)
            {
                Lost++;
                errorsrc |= 1;
                Raise(EvRxdrdy);
                Raise(EvError);
                return;
            }
            Raise(EvRxdrdy);
            fifo.Enqueue(b);
        }

        private void ToBuffer(byte b)
        {
            machine.GetSystemBus(this).WriteByte(rxPtr + rxCount, b);
            rxCount++;
            if(rxCount >= rxMax)
            {
                EndRx();
            }
        }

        private void EndRx()
        {
            rxActive = false;
            rxAmount = rxCount;
            Raise(EvEndrx);
            if((shorts & 0x20) != 0)
            {
                StartRx();
            }
        }

        private void StartRx()
        {
            if(rxMaxReg == 0)
            {
                this.Log(LogLevel.Warning, "STARTRX with RXD.MAXCNT 0");
                return;
            }
            if(rxActive)
            {
                this.Log(LogLevel.Warning, "STARTRX while a transfer is running");
            }
            rxPtr = rxPtrReg;
            rxMax = rxMaxReg;
            rxCount = 0;
            rxActive = true;
            Raise(EvRxstarted);
            while(rxActive && fifo.Count > 0)
            {
                ToBuffer(fifo.Dequeue());
            }
        }

        // ---- events and the interrupt line ----------------------------------
        private void Raise(int bit)
        {
            events |= 1u << bit;
            if(ppi != null)
            {
                ppi.Event((uint)(address + 0x100 + 4 * (uint)bit));
            }
        }

        // IrqDelayMicroseconds > 0: the interrupt line rises that much later
        // than its cause, every time: a processor that has interrupts masked,
        // or is in a handler of the same priority, for that long.  It falls
        // at once when the cause is gone.
        private void UpdateIrq()
        {
            bool want = (events & inten) != 0;
            if(!want)
            {
                late.Enabled = false;
                IRQ.Set(false);
                return;
            }
            if(IrqDelayMicroseconds == 0)
            {
                IRQ.Set(true);
                return;
            }
            if(!IRQ.IsSet && !late.Enabled)
            {
                late.Limit = IrqDelayMicroseconds;
                late.Value = 0;
                late.Enabled = true;
            }
        }

        private void LateIrq()
        {
            late.Enabled = false;
            IRQ.Set((events & inten) != 0);
        }

        // ---- registers ---------------------------------------------------------
        public uint ReadDoubleWord(long offset)
        {
            lock(sync)
            {
                if(offset >= 0x100 && offset < 0x180)
                {
                    return (events >> (int)((offset - 0x100) / 4)) & 1;
                }
                switch(offset)
                {
                case 0x200: return shorts;
                case 0x300: case 0x304: case 0x308: return inten;
                case 0x480: return errorsrc;
                case 0x500: return enable;
                case 0x534: return rxPtrReg;
                case 0x538: return rxMaxReg;
                case 0x53C: return rxAmount;
                case 0x544: return txPtrReg;
                case 0x548: return txMaxReg;
                case 0x54C: return txAmount;
                default:
                    if(offset >= 0x508 && offset <= 0x514) return psel[(offset - 0x508) / 4];
                    if(offset == 0x524) return baud;
                    if(offset == 0x56C) return config;
                    return 0;
                }
            }
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            lock(sync)
            {
                if(offset >= 0x100 && offset < 0x180)
                {
                    if(value == 0)
                    {
                        events &= ~(1u << (int)((offset - 0x100) / 4));
                    }
                }
                else switch(offset)
                {
                case 0x000:
                    if(value != 0) StartRx();
                    break;
                case 0x004:
                    if(value != 0)
                    {
                        if(rxActive)
                        {
                            EndRx();
                        }
                        Raise(EvRxto);
                    }
                    break;
                case 0x008:
                    if(value != 0) StartTx();
                    break;
                case 0x00C:
                    if(value != 0) Raise(EvTxstopped);
                    break;
                case 0x02C:
                    if(value != 0)
                    {
                        // FLUSHRX: what the FIFO holds goes to RXD.PTR
                        uint n = 0;
                        while(fifo.Count > 0 && n < rxMaxReg)
                        {
                            machine.GetSystemBus(this).WriteByte(rxPtrReg + n, fifo.Dequeue());
                            n++;
                        }
                        rxAmount = n;
                        Raise(EvEndrx);
                    }
                    break;
                case 0x200: shorts = value; break;
                case 0x300: inten = value; break;
                case 0x304: inten |= value; break;
                case 0x308: inten &= ~value; break;
                case 0x480: errorsrc &= ~value; break;
                case 0x500: enable = value & 0xF; break;
                case 0x534: rxPtrReg = value; break;
                case 0x538: rxMaxReg = value; break;
                case 0x544: txPtrReg = value; break;
                case 0x548: txMaxReg = value; break;
                case 0x524:
                    baud = value;
                    if(Loopback)
                    {
                        // BAUDRATE = baud * 2^32 / 16 MHz; a character is ten bits
                        double bd = (double)value * 16000000.0 / 4294967296.0;
                        ulong us = bd > 0 ? (ulong)Math.Max(1.0, Math.Round(10000000.0 / bd)) : 87;
                        pace.Limit = us;
                        this.Log(LogLevel.Info, "HmNrfUarte: BAUDRATE 0x{0:X8}, TX pin {1}, RX pin {2}, {3} us a character", value, psel[1] & 0x3F, psel[3] & 0x3F, us);
                    }
                    break;
                case 0x56C: config = value; break;
                default:
                    if(offset >= 0x508 && offset <= 0x514) psel[(offset - 0x508) / 4] = value;
                    break;
                }
            }
            UpdateIrq();
        }

        private void StartTx()
        {
            Raise(EvTxstarted);
            for(uint i = 0; i < txMaxReg; i++)
            {
                byte b = machine.GetSystemBus(this).ReadByte(txPtrReg + i);
                if(XonXoff && b == 0x13)
                {
                    paused = true;
                    lagLeft = xoffLag;
                    continue;
                }
                if(XonXoff && b == 0x11)
                {
                    paused = false;
                    continue;
                }
                if(Loopback)
                {
                    host.Enqueue(b);            // TX wired to RX: it comes back a character time later
                    pace.Enabled = true;
                    Sent++;
                    continue;
                }
                TransmitCharacter(b);
            }
            txAmount = txMaxReg;
            Raise(EvEndtx);
        }

        protected override void CharWritten() { }
        protected override void QueueEmptied() { }

        public GPIO IRQ { get; private set; }
        public long Size { get { return 0x1000; } }
        public override Bits StopBits { get { return Bits.One; } }
        public override Parity ParityBit { get { return Parity.None; } }
        public override uint BaudRate { get { return 115200; } }
        public ulong IrqDelayMicroseconds { get; set; } // every interrupt this late (set from the Renode script)
        public bool XonXoff { get; set; }               // play a terminal that honours XON/XOFF (set from the Renode script)
        public bool Loopback { get; set; }              // TX wired to RX (UARTE1 in tests/nrf52/renode_robot.sh); the character time then follows BAUDRATE
        public ulong Sent { get; private set; }         // bytes sent back to itself in loopback
        public uint Lost { get; private set; }          // bytes lost to an overrun
        public uint Received { get; private set; }      // bytes that arrived while the UARTE was enabled

        private const int EvRxdrdy = 2, EvEndrx = 4, EvEndtx = 8, EvError = 9, EvRxto = 17, EvRxstarted = 19, EvTxstarted = 20, EvTxstopped = 22;
        private readonly IMachine machine;
        private readonly ulong address;
        private readonly HmNrfPpi ppi;
        private readonly LimitTimer pace;
        private readonly LimitTimer late;
        private readonly uint xoffLag;
        private readonly uint fifoDepth;
        private readonly object sync = new object();
        private readonly Queue<byte> fifo = new Queue<byte>();
        private readonly Queue<byte> host = new Queue<byte>();
        private readonly uint[] psel = new uint[4];
        private uint events, inten, shorts, errorsrc, enable, baud, config;
        private bool rxActive, paused;
        private uint rxPtr, rxMax, rxCount, rxAmount, rxPtrReg, rxMaxReg, txPtrReg, txMaxReg, txAmount, lagLeft;
    }

    // The PPI block's programmable channels 0..19: CHEN (0x500), CHENSET
    // (0x504), CHENCLR (0x508), CH[n].EEP (0x510 + 8n), CH[n].TEP (0x514 +
    // 8n).  An enabled channel whose EEP is the address of the event that
    // has just occurred writes 1 to the task register named by its TEP.
    public class HmNrfPpi : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfPpi(IMachine machine)
        {
            this.machine = machine;
        }

        public void Reset()
        {
            chen = 0;
            Array.Clear(eep, 0, eep.Length);
            Array.Clear(tep, 0, tep.Length);
        }

        public void Event(uint eventAddress)
        {
            for(int n = 0; n < 20; n++)
            {
                if((chen & (1u << n)) != 0 && eep[n] == eventAddress && tep[n] != 0)
                {
                    machine.GetSystemBus(this).WriteDoubleWord(tep[n], 1);
                }
            }
        }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x500 || offset == 0x504 || offset == 0x508) return chen;
            if(offset >= 0x510 && offset < 0x5B0)
            {
                long n = (offset - 0x510) / 8;
                return ((offset - 0x510) & 4) == 0 ? eep[n] : tep[n];
            }
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x500) chen = value;
            else if(offset == 0x504) chen |= value;
            else if(offset == 0x508) chen &= ~value;
            else if(offset >= 0x510 && offset < 0x5B0)
            {
                long n = (offset - 0x510) / 8;
                if(((offset - 0x510) & 4) == 0) eep[n] = value; else tep[n] = value;
            }
        }

        public long Size { get { return 0x1000; } }

        private readonly IMachine machine;
        private readonly uint[] eep = new uint[20];
        private readonly uint[] tep = new uint[20];
        private uint chen;
    }

    // A TIMER as a counter: MODE (0x504) Counter, BITMODE (0x508) recorded;
    // once STARTed (0x000; STOP 0x004) every COUNT task (0x008) adds one;
    // CLEAR (0x00C) zeroes; CAPTURE[n] (0x040 + 4n) copies the count to
    // CC[n] (0x540 + 4n).  No timer mode, no compare events.
    public class HmNrfCounter : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfCounter(IMachine machine)
        {
        }

        public void Reset()
        {
            count = 0; started = false; mode = 0; bitmode = 0;
            Array.Clear(cc, 0, cc.Length);
        }

        public uint ReadDoubleWord(long offset)
        {
            if(offset >= 0x540 && offset < 0x558) return cc[(offset - 0x540) / 4];
            if(offset == 0x504) return mode;
            if(offset == 0x508) return bitmode;
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x000) { if(value != 0) started = true; }
            else if(offset == 0x004) { if(value != 0) started = false; }
            else if(offset == 0x008) { if(value != 0 && started && mode != 0) count++; }
            else if(offset == 0x00C) { if(value != 0) count = 0; }
            else if(offset >= 0x040 && offset < 0x058) { if(value != 0) cc[(offset - 0x040) / 4] = count; }
            else if(offset == 0x504) mode = value;
            else if(offset == 0x508) bitmode = value;
            else if(offset >= 0x540 && offset < 0x558) cc[(offset - 0x540) / 4] = value;
        }

        public long Size { get { return 0x1000; } }

        private readonly uint[] cc = new uint[6];
        private uint count, mode, bitmode;
        private bool started;
    }
}
