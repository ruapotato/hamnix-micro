// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// Models of the nRF52840's flash controller (NVMC) and watchdog (WDT) for
// Renode, loaded by the test scripts before the platform (tests/nrf52/
// renode_resc.sh).  Renode 1.17 has no NVMC model at all (its nrf52840
// platform makes the flash plain writable memory) and its watchdog does not
// keep running through a soft reset, which is the property the firmware
// update's trial boot is built on (docs/update.md).
//
// This is MY READING of Nordic's product specification (NVMC, WDT, "Reset
// behavior"), not the chip.  What is modelled:
//
// HmNrfNvmc
//   * the flash (the `flash` memory of the platform) is not writable by
//     the processor unless CONFIG.WEN = 1: a write in any other state
//     changes nothing and is counted (WritesRefused).  That costs speed
//     (every access of the processor to flash, its constants included,
//     then goes through the bus), so it is done only with `Strict true`,
//     which the firmware-update tests set.  Without it the processor's
//     accesses are watched only while CONFIG is not 0 (the write itself
//     is modelled as below), and a stray write to flash with CONFIG = 0
//     goes through unnoticed, as it did before this model existed;
//   * a write can only clear bits: the cell becomes old AND new;
//   * ERASEPAGE (with CONFIG.EEN = 2) sets one 4 KB page to 0xFF.  It takes
//     `eraseMicroseconds` (85 ms): READY reads 0 meanwhile, and the page
//     holds rubbish until it is over (a power cut in between leaves that);
//   * a word write takes `writeMicroseconds` (41 us) of READY = 0; a write
//     or erase started while READY is 0 is refused and counted (Busy);
//   * the real processor is stalled for those times.  Here it runs on and
//     has to wait for READY, as the flasher does anyway; what a stalled
//     processor does to the UART is NOT modelled;
//   * each word's writes since its page was erased are counted; more than
//     two is against the specification (n_WRITE) and counted (Overwrites);
//   * OutOfRange counts every write and erase outside [allowedLo,
//     allowedHi), by default 0x26000..0xEA000 (stage-0, the base image and
//     the overflow part; the rule since 2026-12-01, docs/update.md): the
//     tests want 0 (the model itself carries it out, as the chip would).
//   * for the power-cut tests: CutAfterErases = N and CutAfterWrites = N
//     make the N-th erase from now (just started: the page is rubbish) or
//     the N-th word write the last thing that happens before the power
//     goes: every peripheral is reset as by power-on (the watchdog too,
//     see HmNrfWdt.PowerOn) and the processor starts again; flash is kept.
//   * Crc(address, length): CRC-32 of flash contents, for the tests.
//
// HmNrfWdt
//   * START starts a down counter of CRV + 1 periods of 32768 Hz; RR[0] =
//     0x6E524635 reloads it; at zero the machine is reset;
//   * CRV, RREN and CONFIG cannot be written while it runs;
//   * it KEEPS RUNNING through any reset that it did not cause itself (a
//     soft reset: AIRCR.SYSRESETREQ), with its configuration; its own
//     reset, and PowerOn (a power cycle or the reset pin), stop it;
//   * CONFIG.SLEEP = 0 (pause while the processor sleeps) is not modelled:
//     it always counts.
using System;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.CPU;
using Antmicro.Renode.Peripherals.Memory;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    public class HmNrfNvmc : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfNvmc(IMachine machine, MappedMemory flash, HmNrfWdt wdt = null, ulong allowedLo = 0x26000, ulong allowedHi = 0xEA000,
                         ulong eraseMicroseconds = 85000, ulong writeMicroseconds = 41)
        {
            this.machine = machine;
            this.flash = flash;
            this.wdt = wdt;
            this.allowedLo = allowedLo;
            this.allowedHi = allowedHi;
            this.eraseUs = eraseMicroseconds;
            this.writeUs = writeMicroseconds;
            writes = new byte[flash.Size / 4];
            busy = new LimitTimer(machine.ClockSource, 1000000, this, "nvmcbusy", limit: 100,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.OneShot, eventEnabled: true);
            busy.LimitReached += Done;
            hooked = false;
        }

        // Every write to the flash goes through Program below: hooks on the
        // bus, and the processor's accesses to the flash sent through the
        // bus instead of straight to the memory.  This can only be done
        // once the platform is complete: the scripts call `sysbus.nvmc
        // Attach` after loading it (and the first register access does it
        // if they did not).
        public void Attach()
        {
            if(hooked)
            {
                return;
            }
            hooked = true;
            var bus = machine.GetSystemBus(this);
            bus.SetHookBeforePeripheralWrite<uint>(flash, (value, offset) => Program(offset, value, 4));
            bus.SetHookBeforePeripheralWrite<ushort>(flash, (value, offset) => (ushort)Program(offset, value, 2));
            bus.SetHookBeforePeripheralWrite<byte>(flash, (value, offset) => (byte)Program(offset, value, 1));
            if(strict)
            {
                MarkPages(true);
            }
        }

        public bool Strict
        {
            get { return strict; }
            set
            {
                strict = value;
                if(hooked)
                {
                    MarkPages(strict || config != 0);
                }
            }
        }

        // Which of the processor's accesses to flash go through the bus (and
        // so through Program above): all of them, or none.  A reset of the
        // machine makes the processor model forget (found by the tests:
        // after the first reset no write was counted any more), so with
        // Strict they are marked again at the first write to CONFIG after a
        // reset, which every flash operation begins with; between a reset
        // and that write a stray write to flash is NOT caught.
        private void MarkPages(bool on)
        {
            foreach(var cpu in machine.GetSystemBus(this).GetCPUs())
            {
                var t = cpu as TranslationCPU;
                if(t == null)
                {
                    continue;
                }
                // the processor model's pages are 1 KB; its table has room for each once
                for(ulong a = 0; a < (ulong)flash.Size; a += 0x400)
                {
                    t.ClearPageAccessViaIo(a);
                    if(on)
                    {
                        t.SetPageAccessViaIo(a);
                    }
                }
            }
            marked = on;
            remark = false;
        }

        // What a programmer (the bootloader's drive, a debug probe) does
        // before the tests begin: Blank() erases the whole flash; while
        // Factory is set, writes from the monitor (LoadBinary) go straight
        // in.
        public void Blank()
        {
            Attach();
            for(long page = 0; page < flash.Size; page += 0x1000)
            {
                Fill(page, 0xFF);
            }
            Array.Clear(writes, 0, writes.Length);
        }

        public bool Factory { get { return internalWrite; } set { internalWrite = value; } }

        public void Reset()
        {
            config = 0;
            remark = hooked && strict;
            marked = marked && strict;
            if(dead)
            {
                dead = false;
                foreach(var cpu in machine.GetSystemBus(this).GetCPUs())
                {
                    cpu.IsHalted = false;
                }
            }
            busy.Enabled = false;
            ready = true;
            // an erase that was under way stays what it was: rubbish
            erasing = -1;
        }

        private uint Program(long offset, uint value, int width)
        {
            uint old = width == 4 ? flash.ReadDoubleWord(offset) : width == 2 ? flash.ReadWord(offset) : flash.ReadByte(offset);
            if(internalWrite)
            {
                return value;
            }
            if(dead)
            {
                return old;
            }
            if(config != 1)
            {
                WritesRefused++;
                this.Log(LogLevel.Warning, "write to flash 0x{0:X} with CONFIG = {1}: ignored", offset, config);
                return old;
            }
            if(!ready)
            {
                Busy++;
                this.Log(LogLevel.Warning, "write to flash 0x{0:X} while not READY: ignored", offset);
                return old;
            }
            if((ulong)offset < allowedLo || (ulong)offset >= allowedHi)
            {
                OutOfRange++;
                this.Log(LogLevel.Error, "write to flash 0x{0:X}, outside 0x{1:X}..0x{2:X}", offset, allowedLo, allowedHi);
            }
            if(width != 4 || (offset & 3) != 0)
            {
                Unaligned++;
            }
            if(writes[offset / 4] < 255)
            {
                writes[offset / 4]++;
            }
            if(writes[offset / 4] == 3)
            {
                Overwrites++;
                this.Log(LogLevel.Warning, "third write to flash word 0x{0:X} since its page was erased", offset);
            }
            WordsWritten++;
            StartBusy(writeUs);
            if(CutAfterWrites > 0 && --CutAfterWrites == 0)
            {
                PowerCut();
                return old;             // this word never made it
            }
            return old & value;
        }

        private void StartBusy(ulong us)
        {
            ready = false;
            busy.Limit = us;
            busy.Value = 0;
            busy.Enabled = true;
        }

        private void Done()
        {
            busy.Enabled = false;
            if(erasing >= 0 && !dead)
            {
                Fill(erasing, 0xFF);
                erasing = -1;
            }
            ready = true;
        }

        private void Fill(long page, byte value)
        {
            var b = new byte[0x1000];
            for(int i = 0; i < b.Length; i++)
            {
                b[i] = value == 0xFF ? (byte)0xFF : (byte)(0xA5 ^ (i * 7));
            }
            internalWrite = true;
            flash.WriteBytes(page, b, 0, b.Length);
            internalWrite = false;
        }

        private void Erase(uint address)
        {
            if(dead)
            {
                return;
            }
            if(config != 2)
            {
                WritesRefused++;
                this.Log(LogLevel.Warning, "ERASEPAGE 0x{0:X} with CONFIG = {1}: ignored", address, config);
                return;
            }
            if(!ready)
            {
                Busy++;
                return;
            }
            if(address >= (ulong)flash.Size)
            {
                // UICR and the like: not modelled
                OutOfRange++;
                return;
            }
            long page = address & ~0xFFFL;
            if((ulong)page < allowedLo || (ulong)page >= allowedHi)
            {
                OutOfRange++;
                this.Log(LogLevel.Error, "erase of flash page 0x{0:X}, outside 0x{1:X}..0x{2:X}", page, allowedLo, allowedHi);
            }
            PagesErased++;
            Fill(page, 0x00);           // rubbish until the erase is over
            Array.Clear(writes, (int)(page / 4), 0x400);
            erasing = page;
            StartBusy(eraseUs);
            if(CutAfterErases > 0 && --CutAfterErases == 0)
            {
                PowerCut();
            }
        }

        // The power goes and comes back: flash keeps what it holds at this
        // instant, everything else starts as from power-on.
        // The reset is carried out a little later by the emulator: until
        // then the processor is halted and nothing more reaches the flash.
        public void PowerCut()
        {
            PowerCuts++;
            dead = true;
            if(wdt != null)
            {
                wdt.PowerOn();
            }
            foreach(var cpu in machine.GetSystemBus(this).GetCPUs())
            {
                cpu.IsHalted = true;
            }
            machine.RequestReset();
        }

        public uint ReadDoubleWord(long offset)
        {
            Attach();
            switch(offset)
            {
            case 0x400: case 0x408: return ready ? 1u : 0u;
            case 0x504: return config;
            case 0x540: return icache;
            default: return 0;
            }
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            Attach();
            switch(offset)
            {
            case 0x504:
                config = value & 3;
                if(hooked && (remark || marked != (strict || config != 0)))
                {
                    MarkPages(strict || config != 0);
                }
                break;
            case 0x508: Erase(value); break;
            case 0x540: icache = value; break;
            default: break;
            }
        }

        public uint Crc(ulong address, ulong length)
        {
            uint c = 0xFFFFFFFF;
            var b = flash.ReadBytes((long)address, (int)length);
            foreach(var x in b)
            {
                c ^= x;
                for(int k = 0; k < 8; k++)
                {
                    c = (c & 1) != 0 ? (c >> 1) ^ 0xEDB88320 : c >> 1;
                }
            }
            return ~c;
        }

        public long Size { get { return 0x1000; } }
        public uint WritesRefused { get; set; }     // writes and erases without WEN/EEN
        public uint Busy { get; set; }              // ... started while READY was 0
        public uint OutOfRange { get; set; }        // ... outside the allowed range (carried out all the same)
        public uint Unaligned { get; set; }         // writes that were not whole aligned words
        public uint Overwrites { get; set; }        // words written a third time without an erase
        public uint WordsWritten { get; set; }
        public uint PagesErased { get; set; }
        public uint PowerCuts { get; set; }
        public uint CutAfterErases { get; set; }
        public uint CutAfterWrites { get; set; }

        private readonly IMachine machine;
        private readonly MappedMemory flash;
        private readonly HmNrfWdt wdt;
        private readonly LimitTimer busy;
        private readonly ulong allowedLo, allowedHi, eraseUs, writeUs;
        private readonly byte[] writes;
        private uint config, icache;
        private bool ready = true, hooked, internalWrite, remark, dead, strict, marked;
        private long erasing = -1;
    }

    public class HmNrfWdt : IDoubleWordPeripheral, IKnownSize
    {
        public HmNrfWdt(IMachine machine)
        {
            this.machine = machine;
            timer = new LimitTimer(machine.ClockSource, 32768, this, "wdt", limit: 0xFFFFFFFF,
                direction: Direction.Ascending, enabled: false, workMode: WorkMode.OneShot, eventEnabled: true);
            timer.LimitReached += Bite;
            PowerOn();
        }

        // A reset of the machine.  Only the watchdog's own reset stops it.
        public void Reset()
        {
            if(bitten)
            {
                PowerOn();
                return;
            }
            if(running)
            {
                // the machine's reset may have stopped the clock entry
                ulong v = timer.Value;
                timer.Limit = (ulong)crv + 1;
                timer.Value = v;
                timer.Enabled = true;
            }
        }

        public void PowerOn()
        {
            running = false;
            bitten = false;
            crv = 0xFFFFFFFF;
            rren = 1;
            config = 1;
            timer.Enabled = false;
        }

        private void Bite()
        {
            timer.Enabled = false;
            if(!running)
            {
                return;
            }
            Bites++;
            bitten = true;
            this.Log(LogLevel.Info, "watchdog: reset");
            machine.RequestReset();
        }

        public uint ReadDoubleWord(long offset)
        {
            switch(offset)
            {
            case 0x400: return running ? 1u : 0u;
            case 0x404: return 1;
            case 0x504: return crv;
            case 0x508: return rren;
            case 0x50C: return config;
            default: return 0;
            }
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            switch(offset)
            {
            case 0x000:
                if(value != 0 && !running)
                {
                    running = true;
                    timer.Limit = (ulong)crv + 1;
                    timer.Value = 0;
                    timer.Enabled = true;
                    Starts++;
                }
                break;
            case 0x504: if(!running) crv = value; else Locked++; break;
            case 0x508: if(!running) rren = value & 0xFF; else Locked++; break;
            case 0x50C: if(!running) config = value & 9; else Locked++; break;
            case 0x600:
                if(running && value == 0x6E524635 && (rren & 1) != 0)
                {
                    timer.Value = 0;
                    Feeds++;
                }
                break;
            default: break;
            }
        }

        public long Size { get { return 0x1000; } }
        public bool Running { get { return running; } }
        public uint Starts { get; set; }
        public uint Feeds { get; set; }
        public uint Bites { get; set; }
        public uint Locked { get; set; }            // configuration writes while running (ignored)

        private readonly IMachine machine;
        private readonly LimitTimer timer;
        private bool running, bitten;
        private uint crv, rren, config;
    }
}
