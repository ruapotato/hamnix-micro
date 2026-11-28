// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// A model of the nRF52840's QSPI peripheral with a 2 MB SPI NOR flash chip
// (GD25Q16C) behind it, for Renode, which has none: so that the Feather
// image's flash driver (soc/nrf52/qspi.ad) and the file system on it run in
// tests/nrf52/renode_flash.sh.  Only what that driver uses: ENABLE, PSEL,
// IFCONFIG0/1, TASKS_ACTIVATE, EVENTS_READY and custom instructions.
//
// This is MY READING of Nordic's product specification and of GigaDevice's
// data sheet, the same reading as tests/nrf52/models/qspi_model.ad (kept in
// step by hand), with one difference: nothing here takes time.  An
// instruction is over, and EVENTS_READY set, when the write to CINSTRCONF
// returns; a program or an erase is never busy.  What needs time (bounded
// waits, a busy chip, late code) is tested against the other model
// (tests/nrf52/qspitest.sh).  The chip's rules that do not need time are
// kept: bits only clear, a program wraps inside its 256-byte page, program
// and erase need the write enable latch, an instruction reaches the chip
// only with the six pins the board has (P0.19, 20, 17, 22, 23, 21).
//
// The chip's content is kept in `file` (if given): read when the model is
// created, written back at every program and erase.  A second Renode run
// with the same file is the board after a reset or a power cycle.
using System;
using System.IO;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;

namespace Antmicro.Renode.Peripherals.SPI
{
    public class HmNrfQspi : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfQspi(IMachine machine, string file = null)
        {
            this.file = file;
            for(var i = 0; i < mem.Length; i++) mem[i] = 0xFF;
            if(!string.IsNullOrEmpty(file) && File.Exists(file))
            {
                var d = File.ReadAllBytes(file);
                Array.Copy(d, mem, Math.Min(d.Length, mem.Length));
            }
            Reset();
        }

        public void Reset()
        {
            // the processor's side; the chip keeps its array and its state
            enable = 0; activated = false; ready = 0; ifconfig0 = 0; ifconfig1 = 0x00040480; dat0 = 0; dat1 = 0;
            for(var i = 0; i < psel.Length; i++) psel[i] = 0xFFFFFFFF;
        }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x100) return ready;
            if(offset == 0x500) return enable;
            if(offset >= 0x524 && offset < 0x540) return psel[(offset - 0x524) / 4];
            if(offset == 0x544) return ifconfig0;
            if(offset == 0x600) return ifconfig1;
            if(offset == 0x604) return ready << 3;
            if(offset == 0x638) return dat0;
            if(offset == 0x63C) return dat1;
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x000) { if(value != 0 && enable != 0) { activated = true; ready = 1; } }
            else if(offset == 0x010) activated = false;
            else if(offset == 0x100) { if(value == 0) ready = 0; }
            else if(offset == 0x500) { enable = value & 1; if(enable == 0) activated = false; }
            else if(offset >= 0x524 && offset < 0x540) psel[(offset - 0x524) / 4] = value;
            else if(offset == 0x544) ifconfig0 = value;
            else if(offset == 0x600) ifconfig1 = value;
            else if(offset == 0x638) dat0 = value;
            else if(offset == 0x63C) dat1 = value;
            else if(offset == 0x634) Instruction(value);
            else if(offset == 0x004 || offset == 0x008 || offset == 0x00C)
                this.Log(LogLevel.Error, "HmNrfQspi: a DMA task (offset 0x{0:x}) is not modelled", offset);
        }

        public long Size { get { return 0x1000; } }

        public ulong Programs { get; private set; }
        public ulong Erases { get; private set; }
        public ulong Violations { get; private set; }

        private void Instruction(uint conf)
        {
            if(enable == 0 || !activated) { Violations++; this.Log(LogLevel.Error, "HmNrfQspi: instruction with the peripheral not active"); return; }
            var n = (int)((conf >> 8) & 15) - 1;            // data bytes after the opcode
            var op = conf & 0xFF;
            var tx = new byte[8];
            var rx = new byte[8];
            for(var i = 0; i < 4; i++) { tx[i] = (byte)(dat0 >> (i * 8)); tx[i + 4] = (byte)(dat1 >> (i * 8)); rx[i] = 0xFF; rx[i + 4] = 0xFF; }
            var wired = psel[0] == 19 && psel[1] == 20 && psel[3] == 17 && psel[4] == 22 && psel[5] == 23 && psel[6] == 21;
            var held = (sr2 & 2) == 0 && (conf & 0x3000) != 0x3000;        // WP# or HOLD# low on a chip that has them
            if(wired && !held) Chip(op, n, tx, rx);
            else if(wired) { Violations++; this.Log(LogLevel.Error, "HmNrfQspi: IO2 or IO3 low during an instruction"); }
            dat0 = (uint)(rx[0] | rx[1] << 8 | rx[2] << 16 | rx[3] << 24);
            dat1 = (uint)(rx[4] | rx[5] << 8 | rx[6] << 16 | rx[7] << 24);
            ready = 1;
        }

        private void Chip(uint op, int n, byte[] tx, byte[] rx)
        {
            if(dpd) { if(op == 0xAB) dpd = false; return; }
            var addr = (uint)((tx[0] << 16 | tx[1] << 8 | tx[2]) % mem.Length);
            switch(op)
            {
            case 0x05: for(var i = 0; i < 8; i++) rx[i] = (byte)(wel ? 2 : 0); break;
            case 0x35: for(var i = 0; i < 8; i++) rx[i] = sr2; break;
            case 0x9F: rx[0] = 0xC8; rx[1] = 0x40; rx[2] = 0x15; break;
            case 0x06: wel = true; break;
            case 0x04: wel = false; break;
            case 0xAB: break;
            case 0xB9: dpd = true; break;
            case 0x03:
                for(var i = 3; i < n; i++) rx[i] = mem[(addr + i - 3) % mem.Length];
                break;
            case 0x02:
                if(!wel) { Violations++; this.Log(LogLevel.Error, "HmNrfQspi: program without write enable"); break; }
                for(var i = 3; i < n; i++)
                {
                    var a = (addr & 0xFFFFFF00) | ((addr + (uint)(i - 3)) & 0xFF);     // wraps inside the page
                    if((addr & 0xFF) + (i - 3) > 0xFF) { Violations++; this.Log(LogLevel.Error, "HmNrfQspi: program across a page end"); }
                    mem[a] &= tx[i];
                }
                wel = false; Programs++; Save(addr & 0xFFFFFF00, 256);
                break;
            case 0x20:
                if(!wel) { Violations++; this.Log(LogLevel.Error, "HmNrfQspi: erase without write enable"); break; }
                for(var i = 0; i < 4096; i++) mem[(addr & 0xFFFFF000) + i] = 0xFF;
                wel = false; Erases++; Save(addr & 0xFFFFF000, 4096);
                break;
            default:
                Violations++; this.Log(LogLevel.Error, "HmNrfQspi: opcode 0x{0:x} is not one the driver may send", op);
                break;
            }
        }

        private void Save(uint at, int count)
        {
            if(string.IsNullOrEmpty(file)) return;
            using(var f = new FileStream(file, FileMode.OpenOrCreate, FileAccess.Write))
            {
                if(f.Length < mem.Length) { f.Write(mem, 0, mem.Length); return; }
                f.Seek(at, SeekOrigin.Begin);
                f.Write(mem, (int)at, count);
            }
        }

        private readonly string file;
        private readonly byte[] mem = new byte[0x200000];
        private readonly uint[] psel = new uint[8];
        private uint enable, ready, ifconfig0, ifconfig1, dat0, dat1;
        private bool activated, wel, dpd;
        private byte sr2 = 2;           // quad-enable set, as CircuitPython would have left it
    }
}
