// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// Models for Renode, which has none, of
//   HmNrfUsbd   the nRF52840's USB device controller (USBD) WITH A HOST ON
//               ITS BUS: the host enumerates the device, sets it up as a
//               CDC-ACM serial port and then moves bytes between the
//               device's bulk endpoints and whatever Renode connects to
//               this peripheral as a UART (a socket terminal in
//               tests/nrf52/renode_usb.sh: what /dev/ttyACM0 is on a PC);
//   HmNrfPower  the CLOCK and POWER peripherals (they share an address and
//               an interrupt): the clocks soc/nrf52840/soc.ad starts, and
//               the USB supply's VBUSDETECT / OUTPUTRDY with their events.
//               It stands in for Renode's NRF_CLOCK in the USB test only.
//
// THIS IS MY READING of Nordic's product specification (USBD, POWER), of
// the USB 2.0 specification (chapters 8 and 9) and of CDC PSTN 1.2 -- the
// same reading soc/nrf52/usbd.ad was written from.  A test against it shows
// that the driver and this model agree, and that the driver's own logic
// (descriptors, the control transfers' stages, the queue of DMA transfers,
// flow control) holds together.  It cannot show that the chip agrees.
//
// What the controller's side keeps of the chip's rules:
//   * an endpoint and RAM exchange data only by a DMA transfer (STARTEPIN /
//     STARTEPOUT ... ENDEPIN / ENDEPOUT), which takes time here (30 us), and
//     only one may run at a time: a second one started meanwhile is a
//     broken rule (a line "HmNrfUsbd: RULE ..." in the log, which the test
//     looks for); so is a transfer started without errata 199's register
//     write, a buffer outside RAM, or more than 64 bytes;
//   * endpoint 0: the SETUP packet is in registers at EP0SETUP; data to the
//     host is taken packet by packet (EP0DATADONE each); data from the host
//     comes only after TASKS_EP0RCVOUT; the status stage is answered only
//     after TASKS_EP0STATUS; TASKS_EP0STALL stalls the request;
//     SET_ADDRESS is carried out by the controller without the firmware;
//   * a bulk OUT endpoint takes a packet only when it is enabled and has
//     been made ready (a write to SIZE.EPOUT[n], or the DMA transfer that
//     emptied it); until then the host is NAKed and tries again;
//   * EPDATA / EPDATASTATUS say that a bulk packet went to or came from the
//     host; EVENTCAUSE READY follows ENABLE = 1.
// Not modelled: isochronous endpoints, SOF, remote wake-up, bit-level
// timing, bus errors.
//
// The host (a 1 ms frame timer; one control stage or up to eight bulk
// packets a frame): after the pull-up appears it resets the bus, reads the
// device descriptor (64 bytes asked), sets address 7, reads the device and
// the configuration descriptor (9, then 255 asked) and checks them, reads
// the strings, asks for a device qualifier (a full-speed device must
// stall), sets configuration 1, sets and reads back the line coding and
// opens the port (DTR).  What it finds it logs as "HmNrfUsbd host: ...".
// From the Renode script:
//   sysbus.power Vbus false / true     pull the cable / plug it in
//   sysbus.usbd Dtr false / true       close / open the port (a closed port is not read)
//   sysbus.usbd Suspend / Resume       the bus goes idle / wakes
//   sysbus.usbd Probe                  more requests: status, configuration, clear halt, one that must stall
//   sysbus.usbd HostPacket 7           the host sends bulk packets of at most 7 bytes (short packets)
// Any configuration (drivers/usb/usb.ad builds composite ones): the host
// reads the configuration descriptor's length first, then all of it, and
// takes the first CDC-ACM pair it finds as the console (the UART side of
// this peripheral); with none there is no console.  For the other
// functions a test drives the endpoints itself:
//   sysbus.usbd HostSend EP "hex"      queue a transfer to OUT endpoint EP
//   sysbus.usbd HostSendZlp EP "hex"   ... ended by an empty packet when it is whole packets
//   sysbus.usbd HostRecv EP            what IN endpoint EP has sent since the last call (hex)
//   sysbus.usbd HostCtl BM REQ VAL IDX LEN "hex"   a control request (data: to the device)
//   sysbus.usbd HostCtlResult          "pending", "stall", or the data the device sent ("" for none)
//   sysbus.usbd ConfigDesc             the configuration descriptor last read (hex)
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.UART
{
    public class HmNrfPower : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfPower(IMachine machine, bool vbus = true)
        {
            this.machine = machine;
            IRQ = new GPIO();
            initialVbus = vbus;
            rdy = new LimitTimer(machine.ClockSource, 1000000, this, "usbpwrrdy", limit: 2000,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.OneShot, eventEnabled: true);
            rdy.LimitReached += () => { lock(sync) { if(vbusNow) { outputRdy = true; evPwrRdy = 1; Update(); } } };
            Reset();
        }

        public void Reset()
        {
            lock(sync)
            {
                evHf = 0; evLf = 0; inten = 0; hfstat = 0; lfstat = 0; lfsrc = 0;
                evDet = 0; evRem = 0; evPwrRdy = 0;
                vbusNow = initialVbus; outputRdy = initialVbus;   // a cable that was in before the reset
                rdy.Enabled = false;
            }
            IRQ.Unset();
        }

        public bool Vbus
        {
            get { return vbusNow; }
            set
            {
                lock(sync)
                {
                    if(value == vbusNow) return;
                    vbusNow = value;
                    if(value) { evDet = 1; outputRdy = false; rdy.Value = 0; rdy.Enabled = true; }
                    else { evRem = 1; outputRdy = false; rdy.Enabled = false; }
                    Update();
                }
                if(Usbd != null) Usbd.CableChanged();
            }
        }

        public uint ReadDoubleWord(long offset)
        {
            lock(sync)
            {
                switch(offset)
                {
                case 0x100: return evHf;
                case 0x104: return evLf;
                case 0x11C: return evDet;
                case 0x120: return evRem;
                case 0x124: return evPwrRdy;
                case 0x304: case 0x308: return inten;
                case 0x40C: return hfstat;
                case 0x418: return lfstat;
                case 0x438: return (vbusNow ? 1u : 0u) | (outputRdy ? 2u : 0u);
                case 0x518: return lfsrc;
                case 0x51C: return gpregret;
                default: return 0;
                }
            }
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            lock(sync)
            {
                switch(offset)
                {
                case 0x000: if(value != 0) { evHf = 1; hfstat = 0x10001; } break;
                case 0x004: if(value != 0) hfstat = 0; break;
                case 0x008: if(value != 0) { evLf = 1; lfstat = 0x10000 | (lfsrc & 3); } break;
                case 0x00C: if(value != 0) lfstat = 0; break;
                case 0x100: evHf = value & 1; break;
                case 0x104: evLf = value & 1; break;
                case 0x11C: evDet = value & 1; break;
                case 0x120: evRem = value & 1; break;
                case 0x124: evPwrRdy = value & 1; break;
                case 0x304: inten |= value; break;
                case 0x308: inten &= ~value; break;
                case 0x518: lfsrc = value; break;
                case 0x51C: gpregret = value; break;
                default: break;
                }
                Update();
            }
        }

        private void Update()
        {
            var p = (evHf << 0) | (evLf << 1) | (evDet << 7) | (evRem << 8) | (evPwrRdy << 9);
            IRQ.Set((p & inten) != 0);
        }

        public GPIO IRQ { get; private set; }
        public long Size { get { return 0x1000; } }
        public HmNrfUsbd Usbd;
        private readonly IMachine machine;
        private readonly LimitTimer rdy;
        private readonly object sync = new object();
        private readonly bool initialVbus;
        private uint evHf, evLf, inten, hfstat, lfstat, lfsrc, gpregret, evDet, evRem, evPwrRdy;
        private bool vbusNow, outputRdy;
    }

    public class HmNrfUsbd : UARTBase, IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfUsbd(IMachine machine, HmNrfPower power) : base(machine)
        {
            this.machine = machine;
            this.power = power;
            power.Usbd = this;
            IRQ = new GPIO();
            frame = new LimitTimer(machine.ClockSource, 1000000, this, "usbframe", limit: 1000,
                direction: Direction.Ascending, enabled: true, workMode: WorkMode.Periodic, eventEnabled: true);
            frame.LimitReached += Frame;
            dma = new LimitTimer(machine.ClockSource, 1000000, this, "usbdma", limit: 30,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.OneShot, eventEnabled: true);
            dma.LimitReached += DmaDone;
            Dtr = true;
            HostPacket = 64;
            Reset();
        }

        public override void Reset()
        {
            lock(sync)
            {
                Array.Clear(ev, 0, ev.Length);
                enable = 0; pullup = 0; epinen = 1; epouten = 1; inten = 0; eventcause = 0; epdatastatus = 0;
                usbaddr = 0; lowpower = 0; errata199 = 0; dmaKind = 0;
                for(var i = 0; i < 8; i++) { inValid[i] = false; outHeld[i] = false; outArmed[i] = false; inLen[i] = 0; outLen[i] = 0; inStall[i] = false; outStall[i] = false; }
                Array.Clear(inPtr, 0, 8); Array.Clear(inMax, 0, 8); Array.Clear(inAmount, 0, 8);
                Array.Clear(outPtr, 0, 8); Array.Clear(outMax, 0, 8); Array.Clear(outAmount, 0, 8);
                Array.Clear(setup, 0, 8);
                ep0Rcv = false; ep0Status = false; ep0Stall = false;
                dma.Enabled = false;
                HostDetach("the device was reset");
            }
            IRQ.Unset();
        }

        // ---- the UART side: what a program on the PC reads and writes ----
        public override void WriteChar(byte value)
        {
            lock(sync) { hostOut.Enqueue(value); }
        }

        protected override void CharWritten() { }
        protected override void QueueEmptied() { }

        // ---- registers ----
        public uint ReadDoubleWord(long offset)
        {
            lock(sync)
            {
                if(offset >= 0x100 && offset < 0x164) return ev[(offset - 0x100) / 4];
                if(offset >= 0x480 && offset < 0x4A0) return setup[(offset - 0x480) / 4];
                if(offset >= 0x4A0 && offset < 0x4C0) return (uint)outLen[(offset - 0x4A0) / 4];
                if(offset >= 0x600 && offset < 0x6A0)
                {
                    var n = (offset - 0x600) / 0x14; var r = (offset - 0x600) % 0x14;
                    return r == 0 ? inPtr[n] : r == 4 ? inMax[n] : r == 8 ? inAmount[n] : 0;
                }
                if(offset >= 0x700 && offset < 0x7A0)
                {
                    var n = (offset - 0x700) / 0x14; var r = (offset - 0x700) % 0x14;
                    return r == 0 ? outPtr[n] : r == 4 ? outMax[n] : r == 8 ? outAmount[n] : 0;
                }
                switch(offset)
                {
                case 0x300: case 0x304: case 0x308: return inten;
                case 0x400: return eventcause;
                case 0x46C: return epdatastatus;
                case 0x470: return usbaddr;
                case 0x500: return enable;
                case 0x504: return pullup;
                case 0x510: return epinen;
                case 0x514: return epouten;
                case 0x520: return framecntr;
                case 0x52C: return lowpower;
                case 0xC1C: return errata199;
                default: return 0;
                }
            }
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            lock(sync)
            {
                if(offset >= 0x100 && offset < 0x164) { ev[(offset - 0x100) / 4] = value & 1; UpdateIrq(); return; }
                if(offset >= 0x004 && offset < 0x024) { if(value != 0) StartDma(1, (int)(offset - 0x004) / 4); return; }
                if(offset >= 0x028 && offset < 0x048) { if(value != 0) StartDma(2, (int)(offset - 0x028) / 4); return; }
                if(offset >= 0x4A0 && offset < 0x4C0)
                {
                    var n = (offset - 0x4A0) / 4;
                    if(n != 0 && !outHeld[n]) outArmed[n] = true;
                    return;
                }
                if(offset >= 0x600 && offset < 0x6A0)
                {
                    var n = (offset - 0x600) / 0x14; var r = (offset - 0x600) % 0x14;
                    if(r == 0) inPtr[n] = value; else if(r == 4) inMax[n] = value;
                    return;
                }
                if(offset >= 0x700 && offset < 0x7A0)
                {
                    var n = (offset - 0x700) / 0x14; var r = (offset - 0x700) % 0x14;
                    if(r == 0) outPtr[n] = value; else if(r == 4) outMax[n] = value;
                    return;
                }
                switch(offset)
                {
                case 0x04C: if(value != 0) ep0Rcv = true; break;
                case 0x050: if(value != 0) ep0Status = true; break;
                case 0x054: if(value != 0) ep0Stall = true; break;
                case 0x304: inten |= value; UpdateIrq(); break;
                case 0x308: inten &= ~value; UpdateIrq(); break;
                case 0x400: eventcause &= ~value; break;
                case 0x46C: epdatastatus &= ~value; break;
                case 0x500:
                    if((value & 1) != 0 && enable == 0) { enable = 1; eventcause |= 0x800; Raise(0x158); }
                    else if((value & 1) == 0 && enable != 0)
                    {
                        enable = 0; pullup = 0; dma.Enabled = false; dmaKind = 0;
                        HostDetach("the device switched its controller off");
                    }
                    break;
                case 0x504:
                    pullup = value & 1;
                    if(pullup == 0) HostDetach("the device took its pull-up away");
                    break;
                case 0x50C: break;                              // DTOGGLE: the host here does not check toggles
                case 0x510: epinen = value; break;
                case 0x514: epouten = value; break;
                case 0x518:
                    {
                        var n = value & 7; var st = (value & 0x100) != 0;
                        if((value & 0x80) != 0) inStall[n] = st; else outStall[n] = st;
                    }
                    break;
                case 0x52C: lowpower = value & 1; break;
                case 0xC1C: errata199 = value; break;
                default: break;
                }
            }
        }

        private void Rule(string what)
        {
            Rules++;
            this.Log(LogLevel.Error, "HmNrfUsbd: RULE {0}", what);
        }

        private void Raise(long offset)
        {
            ev[(offset - 0x100) / 4] = 1;
            UpdateIrq();
        }

        private void UpdateIrq()
        {
            var any = false;
            for(var i = 0; i < 25; i++) if(ev[i] != 0 && (inten & (1u << i)) != 0) any = true;
            IRQ.Set(any);
        }

        private void StartDma(int dir, int n)
        {
            if(enable == 0) { Rule("a DMA transfer started with the controller disabled"); return; }
            if(dmaKind != 0) { Rule("a DMA transfer started while another one runs (endpoint " + n + ")"); return; }
            if(errata199 != 0x82) Rule("a DMA transfer started without errata 199's register write");
            if(lowpower != 0) Rule("a DMA transfer started in low power mode");
            var ptr = dir == 1 ? inPtr[n] : outPtr[n];
            var max = dir == 1 ? inMax[n] : outMax[n];
            if(max > 64) { Rule("MAXCNT " + max + " on endpoint " + n); max = 64; }
            if(max != 0 && (ptr < 0x20000000 || ptr + max > 0x20040000)) { Rule("a DMA buffer outside RAM: 0x" + ptr.ToString("x")); return; }
            dmaKind = dir; dmaEp = n;
            dma.Value = 0; dma.Enabled = true;
        }

        private void DmaDone()
        {
            lock(sync)
            {
                if(dmaKind == 0) return;
                var n = dmaEp; var bus = machine.GetSystemBus(this);
                if(dmaKind == 1)
                {
                    var cnt = (int)Math.Min(inMax[n], 64u);
                    for(var i = 0; i < cnt; i++) inBuf[n, i] = bus.ReadByte(inPtr[n] + (ulong)i);
                    inLen[n] = cnt; inValid[n] = true; inAmount[n] = (uint)cnt;
                    dmaKind = 0;
                    Raise(0x108 + 4 * n);
                }
                else
                {
                    var cnt = (int)Math.Min(outMax[n], (uint)outLen[n]);
                    for(var i = 0; i < cnt; i++) bus.WriteByte(outPtr[n] + (ulong)i, outBuf[n, i]);
                    outAmount[n] = (uint)cnt;
                    if(outHeld[n]) { outHeld[n] = false; if(n != 0) outArmed[n] = true; }
                    dmaKind = 0;
                    Raise(0x130 + 4 * n);
                }
            }
        }

        // ---- the host ----
        private class Ctl
        {
            public string Name; public byte Bm, Req; public ushort Val, Idx, Len;
            public byte[] Out; public bool WantStall; public Action<Ctl> Then;
            public List<byte> In = new List<byte>(); public bool Stalled; public int Stage, Sent, Waited;
        }

        private void Say(string what)
        {
            this.Log(LogLevel.Info, "HmNrfUsbd host: {0}", what);
        }

        private void HostDetach(string why)
        {
            if(host != 0) Say("the device is gone from the bus (" + why + ")");
            host = 0; settle = 0; queue.Clear(); cur = null; configured = false; portOpen = false; suspended = false;
        }

        public void CableChanged()
        {
            lock(sync) { if(!power.Vbus) HostDetach("the cable was pulled"); }
        }

        private void Add(string name, byte bm, byte req, ushort val, ushort idx, ushort len, Action<Ctl> then = null, byte[] data = null, bool stall = false)
        {
            queue.Enqueue(new Ctl { Name = name, Bm = bm, Req = req, Val = val, Idx = idx, Len = len, Then = then, Out = data, WantStall = stall });
        }

        private static string Hex(List<byte> b)
        {
            return BitConverter.ToString(b.ToArray()).Replace("-", " ").ToLower();
        }

        private void Enumerate()
        {
            Add("GET_DESCRIPTOR device, 64 asked", 0x80, 6, 0x0100, 0, 64, c =>
            {
                var d = c.In;
                var ok = d.Count == 18 && d[0] == 18 && d[1] == 1 && d[7] == 64 && d[17] == 1;
                Say((ok ? "ok" : "BAD") + ": device descriptor: " + d.Count + " bytes, class " + (d.Count > 4 ? d[4] : 0) + ", " +
                    (d.Count > 11 ? (d[9] << 8 | d[8]).ToString("x4") + ":" + (d[11] << 8 | d[10]).ToString("x4") : "?") + ", ep0 " + (d.Count > 7 ? d[7] : 0));
            });
            Add("SET_ADDRESS 7", 0x00, 5, 7, 0, 0, c => Say((usbaddr == 7 ? "ok" : "BAD") + ": address 7 set by the controller itself"));
            Add("GET_DESCRIPTOR device, 18 asked", 0x80, 6, 0x0100, 0, 18, c => Say((c.In.Count == 18 ? "ok" : "BAD") + ": device descriptor again at the new address: " + c.In.Count + " bytes"));
            Add("GET_DESCRIPTOR configuration, 9 asked", 0x80, 6, 0x0200, 0, 9, c =>
            {
                cfgTotal = c.In.Count == 9 ? c.In[2] | c.In[3] << 8 : -1;
                Say((c.In.Count == 9 && cfgTotal >= 9 ? "ok" : "BAD") + ": configuration descriptor header: " + c.In.Count + " bytes, total length " + cfgTotal);
                if(cfgTotal > 255)
                    queue.Enqueue(new Ctl { Name = "GET_DESCRIPTOR configuration, all", Bm = 0x80, Req = 6, Val = 0x0200, Len = (ushort)cfgTotal, Then = d => CheckConfig(d.In) });
            });
            Add("GET_DESCRIPTOR configuration, 255 asked", 0x80, 6, 0x0200, 0, 255, c => { if(cfgTotal <= 255) CheckConfig(c.In); });
            Add("GET_DESCRIPTOR string 0", 0x80, 6, 0x0300, 0, 255, c => Say((c.In.Count == 4 && c.In[2] == 9 && c.In[3] == 4 ? "ok" : "BAD") + ": language ids: " + Hex(c.In)));
            for(var i = 1; i <= 3; i++)
            {
                var k = i;
                Add("GET_DESCRIPTOR string " + k, 0x80, 6, (ushort)(0x0300 | k), 0x0409, 255, c =>
                {
                    var s = "";
                    for(var j = 2; j + 1 < c.In.Count; j += 2) s += (char)(c.In[j] | c.In[j + 1] << 8);
                    var ok = c.In.Count >= 4 && c.In[0] == c.In.Count && c.In[1] == 3;
                    Say((ok ? "ok" : "BAD") + ": string " + k + ": \"" + s + "\"");
                });
            }
            Add("GET_DESCRIPTOR device qualifier", 0x80, 6, 0x0600, 0, 10, c => Say((c.Stalled ? "ok" : "BAD") + ": device qualifier: " + (c.Stalled ? "stalled, as a full-speed device must" : c.In.Count + " bytes")), null, true);
            Add("SET_CONFIGURATION 1", 0x00, 9, 1, 0, 0, c =>
            {
                configured = !c.Stalled;
                var need = consIn > 0 ? (epinen & (1u << consIn)) != 0 && (epouten & (1u << consOut)) != 0 : true;
                Say((configured && need ? "ok" : "BAD") + ": configuration 1 set; EPINEN " + epinen.ToString("x") + ", EPOUTEN " + epouten.ToString("x"));
                if(consIn == 0) return;
                queue.Enqueue(new Ctl { Name = "SET_LINE_CODING 115200 8N1", Bm = 0x21, Req = 0x20, Idx = (ushort)consIf, Len = 7, Then = d => Say((d.Stalled ? "BAD" : "ok") + ": line coding set"), Out = new byte[] { 0x00, 0xC2, 0x01, 0x00, 0x00, 0x00, 0x08 } });
                queue.Enqueue(new Ctl { Name = "GET_LINE_CODING", Bm = 0xA1, Req = 0x21, Idx = (ushort)consIf, Len = 7, Then = d => Say((Hex(d.In) == "00 c2 01 00 00 00 08" ? "ok" : "BAD") + ": line coding read back: " + Hex(d.In)) });
                if(Dtr) OpenPort(true);
            });
        }

        private void OpenPort(bool on)
        {
            if(consIn == 0) return;
            Add("SET_CONTROL_LINE_STATE " + (on ? "DTR RTS" : "none"), 0x21, 0x22, (ushort)(on ? 3 : 0), (ushort)consIf, 0, c =>
            {
                portOpen = on && !c.Stalled;
                Say((c.Stalled ? "BAD" : "ok") + ": the port is " + (on ? "open" : "closed"));
            });
        }

        private void CheckConfig(List<byte> d)
        {
            var eps = new List<string>(); var ifs = 0; var cdc = 0; var ok = d.Count == cfgTotal;
            cfg = d.ToArray();
            consIf = -1; consIn = 0; consOut = 0;
            var acm = -1; var inAcmData = false;
            for(var i = 0; i + 1 < d.Count && d[i] != 0; i += d[i])
            {
                if(d[i + 1] == 4 && i + 7 < d.Count)
                {
                    ifs++;
                    if(d[i + 5] == 2 && d[i + 6] == 2 && consIf < 0) acm = d[i + 2];
                    inAcmData = d[i + 5] == 0x0A && acm >= 0 && consIf < 0 && d[i + 4] == 2;
                    if(inAcmData) consIf = acm;
                }
                if(d[i + 1] == 0x24) cdc++;
                if(d[i + 1] == 5 && i + 6 < d.Count)
                {
                    eps.Add(d[i + 2].ToString("x2") + (d[i + 3] == 2 ? " bulk " : d[i + 3] == 3 ? " interrupt " : " ? ") + (d[i + 4] | d[i + 5] << 8));
                    if(inAcmData && d[i + 3] == 2) { if((d[i + 2] & 0x80) != 0) consIn = d[i + 2] & 7; else consOut = d[i + 2] & 7; }
                }
                if(i + d[i] > d.Count) ok = false;
            }
            if(d.Count == 67)
                ok = ok && ifs == 2 && cdc == 4 && eps.Count == 3 && eps.Contains("01 bulk 64") && eps.Contains("81 bulk 64") && eps.Contains("82 interrupt 8");
            Say((ok ? "ok" : "BAD") + ": configuration descriptor: " + d.Count + " bytes, " + ifs + " interfaces, " + cdc + " CDC descriptors, endpoints " + string.Join(", ", eps));
            Say("console: " + (consIn > 0 ? "interface " + consIf + ", IN " + consIn + ", OUT " + consOut : "none"));
        }

        // ---- endpoints for a test (the functions other than the console) ----
        private static byte[] Unhex(string h)
        {
            h = h.Replace(" ", "");
            var b = new byte[h.Length / 2];
            for(var i = 0; i < b.Length; i++) b[i] = Convert.ToByte(h.Substring(2 * i, 2), 16);
            return b;
        }

        public void HostSend(int ep, string hex) { lock(sync) { hostTx[ep & 7].Enqueue(new Xfer { Data = Unhex(hex), Zlp = false }); } }
        public void HostSendZlp(int ep, string hex) { lock(sync) { hostTx[ep & 7].Enqueue(new Xfer { Data = Unhex(hex), Zlp = true }); } }

        public string HostRecv(int ep)
        {
            lock(sync)
            {
                var r = BitConverter.ToString(hostRx[ep & 7].ToArray()).Replace("-", "").ToLower();
                hostRx[ep & 7].Clear();
                return r.Length == 0 ? "none" : r;
            }
        }

        public void HostCtl(int bm, int req, int val, int idx, int len, string hex)
        {
            lock(sync)
            {
                ctlResult = "pending";
                var data = hex.Length > 0 && hex != "-" ? Unhex(hex) : null;
                queue.Enqueue(new Ctl { Name = "test request " + req.ToString("x2"), Bm = (byte)bm, Req = (byte)req, Val = (ushort)val, Idx = (ushort)idx, Len = (ushort)len,
                    Out = data, WantStall = true, Then = c => { ctlResult = c.Stalled ? "stall" : (BitConverter.ToString(c.In.ToArray()).Replace("-", "").ToLower()); } });
            }
        }

        public string HostCtlResult() { lock(sync) { return ctlResult.Length == 0 ? "empty" : ctlResult; } }
        public string ConfigDesc() { lock(sync) { return BitConverter.ToString(cfg).Replace("-", "").ToLower(); } }

        private class Xfer { public byte[] Data; public bool Zlp; public int Sent; }

        public void Probe()
        {
            lock(sync)
            {
                Add("GET_STATUS device", 0x80, 0, 0, 0, 2, c => Say((Hex(c.In) == "00 00" ? "ok" : "BAD") + ": device status: " + Hex(c.In)));
                Add("GET_CONFIGURATION", 0x80, 8, 0, 0, 1, c => Say((Hex(c.In) == "01" ? "ok" : "BAD") + ": configuration read back: " + Hex(c.In)));
                Add("GET_DESCRIPTOR configuration, 3 asked", 0x80, 6, 0x0200, 0, 3, c => Say((Hex(c.In) == "09 02 43" ? "ok" : "BAD") + ": a descriptor cut to 3 bytes: " + Hex(c.In)));
                Add("CLEAR_FEATURE halt, endpoint 81", 0x02, 1, 0, 0x81, 0, c => Say((c.Stalled ? "BAD" : "ok") + ": halt cleared on the bulk IN endpoint"));
                Add("a vendor request", 0xC0, 0x55, 0, 0, 4, c => Say((c.Stalled ? "ok" : "BAD") + ": an unknown request: " + (c.Stalled ? "stalled" : "answered")), null, true);
                Add("GET_LINE_CODING after the stall", 0xA1, 0x21, 0, 0, 7, c => Say((Hex(c.In) == "00 c2 01 00 00 00 08" ? "ok" : "BAD") + ": the next request after a stall is answered: " + Hex(c.In)));
            }
        }

        public void Suspend()
        {
            lock(sync)
            {
                if(host != 2) return;
                suspended = true; eventcause |= 0x100; Raise(0x158);
                Say("the bus is suspended");
            }
        }

        public void Resume()
        {
            lock(sync)
            {
                if(!suspended) return;
                suspended = false; eventcause |= 0x200; Raise(0x158);
                Say("the bus is resumed");
            }
        }

        public bool Dtr
        {
            get { return dtr; }
            set { lock(sync) { dtr = value; if(host == 2 && configured) OpenPort(value); } }
        }

        private void Frame()
        {
            lock(sync)
            {
                if(enable == 0 || pullup == 0 || !power.Vbus) { if(host != 0) HostDetach("no pull-up"); return; }
                if(host == 0)
                {
                    if(++settle < 20) return;
                    // bus reset
                    for(var i = 0; i < 8; i++) { inValid[i] = false; outHeld[i] = false; outArmed[i] = false; }
                    usbaddr = 0; ep0Rcv = false; ep0Status = false; ep0Stall = false;
                    Raise(0x100);
                    host = 1; settle = 0; Resets++;
                    Say("a device appeared: bus reset");
                    return;
                }
                if(host == 1) { if(++settle < 10) return; host = 2; Enumerate(); }
                if(suspended) return;
                framecntr = (framecntr + 1) & 0x7FF;   // the start-of-frame: FRAMECNTR
                if(cur == null && queue.Count > 0) cur = queue.Dequeue();
                if(cur != null) { Control(); return; }
                if(!configured) return;
                var co = consOut; var ci = consIn;
                for(var k = 0; k < 8; k++)
                {
                    var did = false;
                    if(ci > 0 && hostOut.Count > 0 && (epouten & (1u << co)) != 0 && outArmed[co] && !outHeld[co] && !outStall[co])
                    {
                        var n = Math.Min(Math.Min(hostOut.Count, 64), (int)Math.Max(HostPacket, 1u));
                        for(var i = 0; i < n; i++) outBuf[co, i] = hostOut.Dequeue();
                        outLen[co] = n; outHeld[co] = true; outArmed[co] = false;
                        epdatastatus |= 1u << (16 + co); Raise(0x160);
                        BytesToDevice += (uint)n; did = true;
                    }
                    if(ci > 0 && portOpen && (epinen & (1u << ci)) != 0 && inValid[ci] && !inStall[ci])
                    {
                        for(var i = 0; i < inLen[ci]; i++) TransmitCharacter(inBuf[ci, i]);
                        BytesFromDevice += (uint)inLen[ci];
                        if(inLen[ci] == 0) EmptyPackets++;
                        inValid[ci] = false;
                        epdatastatus |= 1u << ci; Raise(0x160);
                        did = true;
                    }
                    for(var e = 1; e < 8; e++)
                    {
                        if(e != co && hostTx[e].Count > 0 && (epouten & (1u << e)) != 0 && outArmed[e] && !outHeld[e] && !outStall[e])
                        {
                            var x = hostTx[e].Peek();
                            var n = Math.Min(x.Data.Length - x.Sent, 64);
                            for(var i = 0; i < n; i++) outBuf[e, i] = x.Data[x.Sent + i];
                            x.Sent += n;
                            if(x.Sent >= x.Data.Length && (n < 64 || !x.Zlp || x.Data.Length == 0 || n == 0)) hostTx[e].Dequeue();
                            outLen[e] = n; outHeld[e] = true; outArmed[e] = false;
                            epdatastatus |= 1u << (16 + e); Raise(0x160);
                            did = true;
                        }
                        if(e != ci && inValid[e] && (epinen & (1u << e)) != 0 && !inStall[e])
                        {
                            for(var i = 0; i < inLen[e]; i++) hostRx[e].Add(inBuf[e, i]);
                            inValid[e] = false;
                            epdatastatus |= 1u << e; Raise(0x160);
                            did = true;
                        }
                    }
                    if(!did) break;
                }
            }
        }

        private void Finish(bool stalled)
        {
            var c = cur; cur = null;
            c.Stalled = stalled;
            if(stalled && !c.WantStall) Say("BAD: " + c.Name + ": stalled");
            ep0Stall = false;
            if(c.Then != null) c.Then(c);
        }

        private void Control()
        {
            var c = cur;
            if(++c.Waited > 3000) { Say("BAD: " + c.Name + ": no answer in 3 s (stage " + c.Stage + ")"); cur = null; return; }
            switch(c.Stage)
            {
            case 0:
                ep0Rcv = false; ep0Status = false; ep0Stall = false; inValid[0] = false; outHeld[0] = false;
                setup[0] = c.Bm; setup[1] = c.Req; setup[2] = (uint)(c.Val & 0xFF); setup[3] = (uint)(c.Val >> 8);
                setup[4] = (uint)(c.Idx & 0xFF); setup[5] = (uint)(c.Idx >> 8); setup[6] = (uint)(c.Len & 0xFF); setup[7] = (uint)(c.Len >> 8);
                Setups++;
                Raise(0x15C);
                if(c.Bm == 0 && c.Req == 5) { usbaddr = c.Val; c.Stage = 5; }       // SET_ADDRESS: the controller's own
                else c.Stage = c.Len == 0 ? 3 : (c.Bm & 0x80) != 0 ? 1 : 2;
                break;
            case 1:     // data to the host
                if(ep0Stall) { Finish(true); break; }
                if(!inValid[0]) break;
                for(var i = 0; i < inLen[0]; i++) c.In.Add(inBuf[0, i]);
                inValid[0] = false;
                var last = inLen[0] < 64 || c.In.Count >= c.Len;
                if(c.In.Count > c.Len) Say("BAD: " + c.Name + ": more data than asked for");
                Raise(0x128);
                if(last) c.Stage = 4;
                break;
            case 2:     // data from the host
                if(ep0Stall) { Finish(true); break; }
                if(!ep0Rcv) break;
                {
                    var n = Math.Min(c.Out.Length - c.Sent, 64);
                    for(var i = 0; i < n; i++) outBuf[0, i] = c.Out[c.Sent + i];
                    outLen[0] = n; outHeld[0] = true; c.Sent += n; ep0Rcv = false;
                    Raise(0x128);
                    if(c.Sent >= c.Out.Length) c.Stage = 3;
                }
                break;
            case 3:     // status, device to host
            case 4:     // status, host to device
                if(ep0Stall) { Finish(true); break; }
                if(c.Stage == 3 && c.Out != null && outHeld[0]) break;      // the firmware has not read the data yet
                if(ep0Status) { ep0Status = false; Finish(false); }
                break;
            case 5:
                if(ep0Status || ep0Rcv || ep0Stall) Say("note: the firmware answered SET_ADDRESS, which the controller does itself");
                Finish(false);
                break;
            }
        }

        public GPIO IRQ { get; private set; }
        public long Size { get { return 0x1000; } }
        public override Bits StopBits { get { return Bits.One; } }
        public override Parity ParityBit { get { return Parity.None; } }
        public override uint BaudRate { get { return 115200; } }
        public uint HostPacket { get; set; }
        public uint Rules { get; private set; }
        public uint Resets { get; private set; }
        public uint Setups { get; private set; }
        public uint BytesToDevice { get; private set; }
        public uint BytesFromDevice { get; private set; }
        public uint EmptyPackets { get; private set; }
        public uint HostWaiting { get { lock(sync) { return (uint)hostOut.Count; } } }

        private readonly IMachine machine;
        private readonly HmNrfPower power;
        private readonly LimitTimer frame, dma;
        private uint framecntr;
        private readonly object sync = new object();
        private readonly uint[] ev = new uint[25];
        private readonly uint[] setup = new uint[8];
        private readonly uint[] inPtr = new uint[8], inMax = new uint[8], inAmount = new uint[8];
        private readonly uint[] outPtr = new uint[8], outMax = new uint[8], outAmount = new uint[8];
        private readonly byte[,] inBuf = new byte[8, 64], outBuf = new byte[8, 64];
        private readonly int[] inLen = new int[8], outLen = new int[8];
        private readonly bool[] inValid = new bool[8], outHeld = new bool[8], outArmed = new bool[8], inStall = new bool[8], outStall = new bool[8];
        private readonly Queue<byte> hostOut = new Queue<byte>();
        private readonly Queue<Ctl> queue = new Queue<Ctl>();
        private Ctl cur;
        private int cfgTotal = 67, consIf = 0, consIn = 1, consOut = 1;
        private byte[] cfg = new byte[0];
        private string ctlResult = "";
        private readonly Queue<Xfer>[] hostTx = { new Queue<Xfer>(), new Queue<Xfer>(), new Queue<Xfer>(), new Queue<Xfer>(), new Queue<Xfer>(), new Queue<Xfer>(), new Queue<Xfer>(), new Queue<Xfer>() };
        private readonly List<byte>[] hostRx = { new List<byte>(), new List<byte>(), new List<byte>(), new List<byte>(), new List<byte>(), new List<byte>(), new List<byte>(), new List<byte>() };
        private uint enable, pullup, epinen, epouten, inten, eventcause, epdatastatus, usbaddr, lowpower, errata199;
        private int dmaKind, dmaEp, host, settle;
        private bool ep0Rcv, ep0Status, ep0Stall, configured, portOpen, suspended, dtr;
    }
}
