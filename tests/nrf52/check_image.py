#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# check_image.py FACTS BUILD_DIR
#
# The Feather nRF52840 image against what Adafruit's UF2 bootloader needs
# (FACTS: tests/nrf52/feather_facts.txt, extracted from its sources) and
# against itself: the ELF (llvm-readelf/llvm-nm), the Intel HEX, the UF2
# file and the pin and bootloader constants of boards/feather_nrf52840/
# board.ad.  Prints one line per check; exit status = failures.
import re, struct, subprocess, sys

facts = {}
for line in open(sys.argv[1]):
    if line.startswith('#') or not line.strip():
        continue
    k, v = line.split('#')[0].split()
    facts[k] = v
B = sys.argv[2]
fails = 0
n = 0


def check(cond, msg):
    global fails, n
    n += 1
    print(("ok: " if cond else "FAIL: ") + msg)
    if not cond:
        fails += 1


def num(k):
    return int(facts[k].split('@')[0], 0)


syms = {}
for line in subprocess.run(['llvm-nm', f'{B}/hmicro.elf'], capture_output=True, text=True).stdout.split('\n'):
    p = line.split()
    if len(p) == 3:
        syms[p[2]] = int(p[0], 16)

app = num('SD_S140_6_1_1_APP_START')
mbr = num('BL_MBR_SIZE')
bl_start = num('BL_REGION_START')
user_end = bl_start - num('BL_APP_DATA_RESERVED')
check(num('BL_FLASH_ORIGIN') == bl_start, f"bootloader at 0x{bl_start:x} (linker script and dfu_types.h agree)")
check(facts['BL_SD_DEFAULT_NRF52840'] == '6.1.1', "Adafruit's nRF52840 bootloaders are built with S140 6.1.1")
mk = open('boards/feather_nrf52840/board.mk').read()
check(re.search(r'^NRF_APP_START \?= 0x0*26000$', mk, re.M) is not None and app == 0x26000,
      f"NRF_APP_START 0x26000 = S140 6.1.1's own size word (SD_SIZE_GET); 7.3.0 would be 0x{num('SD_S140_7_3_0_APP_START'):x}")
# Since the firmware self-update (docs/update.md) the application area
# begins with stage-0 (boot/nrf52/), and the system image, the ELF, follows.
S0 = 0x2000
main = app + S0
check(syms['hmicro_vectors'] == main and syms['__vectors_start'] == main and syms['__stage0_size'] == S0,
      f"the system image's vector table at 0x{main:x}, behind stage-0's {S0 // 1024} KB at the application start 0x{app:x}")

ph = subprocess.run(['llvm-readelf', '-l', f'{B}/hmicro.elf'], capture_output=True, text=True).stdout
loads = [l.split() for l in ph.split('\n') if l.strip().startswith('LOAD')]
bad = [l for l in loads if int(l[4], 16) and not (main <= int(l[3], 16) < user_end)]
check(loads and not bad, f"every ELF load segment with file contents has its load address inside 0x{main:x}..0x{user_end:x} "
      f"({len(loads)} segments; programming the ELF over SWD writes nothing else)")

# the image's bytes, from the HEX
mem = {}
base = 0
for line in open(f'{B}/hmicro.hex'):
    r = bytes.fromhex(line.strip()[1:])
    c, a, t = r[0], (r[1] << 8) | r[2], r[3]
    if t == 0:
        for i in range(c):
            mem[base + a + i] = r[4 + i]
    elif t == 4:
        base = int.from_bytes(r[4:6], 'big') << 16
    elif t == 2:
        base = int.from_bytes(r[4:6], 'big') << 4
lo, hi = min(mem), max(mem) + 1
check(lo == app, f"the HEX starts at 0x{lo:x}: nothing for the MBR (0..0x{mbr:x}) or the SoftDevice (0x{mbr:x}..0x{app:x})")
check(hi <= user_end, f"the HEX ends at 0x{hi:x}, below the bootloader's application-data area (0x{user_end:x}..0x{bl_start:x})")
w = lambda a: int.from_bytes(bytes(mem.get(a + i, 0xFF) for i in range(4)), 'little')
s0syms = {}
for line in subprocess.run(['llvm-nm', f'{B}/stage0/stage0.elf'], capture_output=True, text=True).stdout.split('\n'):
    p = line.split()
    if len(p) == 3:
        s0syms[p[2]] = int(p[0], 16)
flsyms = {}
for line in subprocess.run(['llvm-nm', f'{B}/stage0/flasher.elf'], capture_output=True, text=True).stdout.split('\n'):
    p = line.split()
    if len(p) == 3:
        flsyms[p[2]] = int(p[0], 16)
sp, rst = w(app), w(app + 4)
check(sp == 0x20040000 and w(app) != 0xFFFFFFFF,
      f"word 0 of the application area = stage-0's initial MSP 0x{sp:08x}, the end of RAM; not 0xFFFFFFFF (bootloader_app_is_valid: an erased first word means 'no application')")
check(rst & 1 and app <= rst < app + 0x1000 and (rst & ~1) == s0syms['s0_reset'],
      f"word 1 = stage-0's reset stub|1 = 0x{rst:08x}, in the first page of the application area")
check(all(w(app + 4 * i) == (s0syms['s0_fault'] | 1) for i in range(2, 16)), "stage-0's other 14 vectors are its fault stub (reset)")
t = [w(app + 0x40 + 4 * i) for i in range(11)]
check(t[0] == 0x30534D48 and t[1] == 2 and t[2] == 1 and t[7] == S0 and t[8] == 0xAD000 and t[9] == 15 and t[10] == 0xEA000 == user_end,
      f"stage-0's table at 0x{app + 0x40:x}: magic, stage-0 version {t[1]}, protocol {t[2]}, size 0x{t[7]:x}, base limit 0x{t[8]:x}, trial {t[9]} s, "
      f"writes below 0x{t[10]:x} = the start of the bootloader's application-data area")
blob = bytes(mem[a] for a in range(t[3], t[3] + t[4]))
check(app + 0x80 <= t[3] and t[3] + t[4] <= app + S0 and t[4] % 4 == 0 and blob == open(f'{B}/stage0/flasher.bin', 'rb').read(),
      f"the flasher blob: {t[4]} bytes at 0x{t[3]:x}, inside stage-0 ({app + S0 - t[3] - t[4]} bytes of stage-0 unused), identical to flasher.bin")
check(t[5] == flsyms['__fl_start'] == 0x2003C000 and t[6] == flsyms['fl_entry'] | 1 and flsyms['fl_entry'] == t[5]
      and flsyms['__fl_end'] - flsyms['__fl_start'] == t[4],
      f"it is linked for, and the table names, RAM 0x{t[5]:x}; entry = its first byte")
ram = [v for k, v in flsyms.items()]
check(all(0x2003C000 <= v <= 0x20040000 for v in ram) and flsyms['__fl_bss_end'] <= 0x20040000 - 2048,
      f"every symbol of the flasher lies in 0x2003C000..0x20040000 (the top 16 KB of RAM: blob {t[4]}, .bss {flsyms['__fl_bss_end'] - flsyms['__fl_bss_start']}, "
      f"{0x20040000 - flsyms['__fl_bss_end']} left for its stack)")
und = subprocess.run(['llvm-nm', '-u', f'{B}/stage0/flasher.elf'], capture_output=True, text=True).stdout.strip()
dis = open(f'{B}/stage0/flasher.lst').read()
far = [l for l in dis.split('\n') if re.search(r'\tbl?x?\t0x[0-9a-f]+', l) and not re.search(r'0x2003[c-f][0-9a-f]{3}\b', l)]
check(und == '' and not far and not re.search(r'\bv(ldr|str|add|mul|mov|push|pop|cvt)', dis),
      "the flasher has no undefined symbol, no branch out of its RAM image, no FPU instruction")
h = [w(main + 0x100 + 4 * i) for i in range(6)]
img = bytes(mem.get(a, 0xFF) for a in range(main, hi))
import zlib
crc = zlib.crc32(img[0x118:], zlib.crc32(img[:0x10C])) & 0xFFFFFFFF
check(h[0] == 0x57464D48 and h[1] == 1 and h[2] == hi - main == syms['__flash_end'] - main and h[2] % 4 == 0 and syms['hmicro_fwhdr'] == main + 0x100,
      f"the image's table at 0x{main + 0x100:x}: magic, version 1, length {h[2]} = to the end of the HEX = to __flash_end")
check(h[3] == crc and h[4] == 0 and h[5] == 0, f"its CRC-32 {h[3]:08x} is that of the image without the CRC word and the two state words; those are 0, 0 (confirmed: a UF2 copy starts without a trial)")
check(len(mem) == hi - lo, "the HEX defines every byte from the application start to the end of the image (the unused space too, as 0xFF: it is part of the CRC)")
sp, rst = w(main), w(main + 4)
check(0x20000000 <= sp <= 0x20040000 and sp % 4 == 0 and sp == syms['__stack_top'],
      f"the image's word 0 = initial MSP 0x{sp:08x} = __stack_top, in RAM, aligned (stage-0 checks it)")
check(rst & 1 and main <= rst < hi and (rst & ~1) == syms['Reset_Handler'],
      f"the image's word 1 = Reset_Handler|1 = 0x{rst:08x}, inside the image (stage-0 checks it)")
for i, s in ((11, 'svc_handler'), (14, 'pendsv_handler'), (16 + 0, 'board_power_handler'), (16 + 2, 'uart0_rx_handler'), (16 + 6, 'board_gpiote_handler'), (16 + 17, 'board_rtc1_handler'), (16 + 39, 'board_usbd_handler'), (16 + 40, 'board_uarte1_handler')):
    check(w(main + 4 * i) == syms[s] | 1, f"vector {i} = {s}")
others = [w(main + 4 * i) for i in range(16, 64) if i not in (16, 18, 22, 33, 55, 56)]
check(all(x == syms['irq_default_handler'] | 1 for x in others), "the other 42 interrupt vectors are the default handler")
magic, off = facts['BL_SINGLE_TAP_MAGIC'].split('@')
check(w(app + int(off, 0)) != int(magic, 0), f"no {magic} at 0x{app + int(off, 0):x} (it would make one reset enter the bootloader)")
rlo, rhi = syms['__romfs_start'], syms['__romfs_end']
check(rlo == 0x60000, f"the ROM table (/bin) at 0x{rlo:x}")
win = 256
while not ((rlo - (rlo & ~(win - 1))) % (win // 8) == 0 and rhi <= (rlo & ~(win - 1)) + win):
    win <<= 1
wbase = rlo & ~(win - 1)
first, last = (rlo - wbase) // (win // 8), -(-(rhi - wbase) // (win // 8))
check(wbase % win == 0 and wbase + win <= 0x100000,
      f"its MPU region: {win // 1024} KB at 0x{wbase:x}, sub-regions {first}..{last - 1} of 8 enabled (0x{wbase + first * win // 8:x}..0x{wbase + last * win // 8:x})")
check(syms['__text_end'] <= wbase + first * (win // 8), f"kernel code ends at 0x{syms['__text_end']:x}, below the part of the region open to processes")
check(syms['__flash_end'] <= 0xAD000,
      f"the base image ends at 0x{syms['__flash_end']:x}, below 0xAD000 (Adafruit bootloader 0.2.6 silently drops UF2 blocks from there on); "
      f"{0xAD000 - syms['__flash_end']} bytes to spare; kernel code {0x60000 - syms['__text_end']} bytes below the /bin window")
check(syms['__prog_end'] == 0x20040000 and syms['__heap_end'] <= syms['__prog_start'], "the program arena ends at the end of RAM, after the kernel heap")
check(syms['__prog_start'] <= 0x20020000 <= syms['__prog_end'] - 0x1C000, "a 112 KB shell block fits at 0x20020000 (its 128 KB boundary)")

# UF2
data = open(f'{B}/hmicro.uf2', 'rb').read()
check(len(data) % 512 == 0 and len(data) > 0, f"UF2: {len(data) // 512} blocks of 512 bytes")
blocks = [data[i:i + 512] for i in range(0, len(data), 512)]
fam = num('BL_UF2_FAMILY_NRF52840')
good = True
seen = {}
for i, b in enumerate(blocks):
    m0, m1, flags, addr, size, bno, nblk, family = struct.unpack('<8I', b[:32])
    end, = struct.unpack('<I', b[508:])
    if (m0, m1, end) != (0x0A324655, 0x9E5D5157, 0x0AB16F30) or flags != 0x2000 or size != 256 or family != fam \
            or bno != i or nblk != len(blocks) or addr % 256 or not (app <= addr and addr + 256 <= user_end) or addr in seen:
        good = False
        print(f"  block {i}: magic {m0:x}/{m1:x}/{end:x} flags {flags:x} addr {addr:x} size {size} no {bno}/{nblk} family {family:x}")
        break
    seen[addr] = b[32:32 + 256]
    if b[32 + 256:508] != bytes(508 - 32 - 256):
        good = False
        print(f"  block {i}: padding after the payload is not zero")
        break
check(good, f"UF2: every block has both start magics and the end magic, flags 0x2000 (family id), family 0x{fam:08x}, "
      f"256-byte payload at a 256-aligned address inside 0x{app:x}..0x{user_end:x}, block numbers 0..{len(blocks) - 1} of {len(blocks)}")
same = all(seen.get(a // 256 * 256, b'\xff' * 256)[a % 256] == v for a, v in mem.items())
check(same and set(seen) == {a // 256 * 256 for a in mem}, "UF2: its blocks hold exactly the HEX's bytes (gaps 0xFF)")
check(len(blocks) < 1024 * 1024 // 256 + 100, "UF2: fewer blocks than the bootloader's MAX_BLOCKS (CFG_UF2_FLASH_SIZE/256 + 100)")

# board.ad constants against the extracted pin facts
bd = open('boards/feather_nrf52840/board.ad').read()
c = lambda name: int(re.search(rf'^{name}: \w+ = (0x[0-9A-Fa-f]+|\d+)', bd, re.M).group(1), 0)
check(c('PIN_TX') == num('AR_SERIAL1_TX_EXPRESS') == num('AR_SERIAL1_TX_SENSE'), f"TX pin P0.{c('PIN_TX')} = Arduino Serial1 TX (D0) on the Express and the Sense")
check(c('PIN_RX') == num('AR_SERIAL1_RX_EXPRESS') == num('AR_SERIAL1_RX_SENSE'), f"RX pin P0.{c('PIN_RX')} = Arduino Serial1 RX (D1) on both")
check(c('PIN_LED_EXPRESS') == num('AR_LED_RED_EXPRESS') == num('BL_LED_PRIMARY_EXPRESS'), "red LED P1.15 (Express): Arduino LED_RED and the bootloader's LED_PRIMARY_PIN")
check(c('PIN_LED_SENSE') == num('AR_LED_RED_SENSE') == num('BL_LED_PRIMARY_SENSE'), "red LED P1.09 (Sense): Arduino LED_RED and the bootloader's LED_PRIMARY_PIN")
dv = open('boards/feather_nrf52840/devices.ad').read()
d = lambda name: int(re.search(rf'^{name}: \w+ = (0x[0-9A-Fa-f]+|\d+)', dv, re.M).group(1), 0)
check(all(d('PIN_QSPI_' + q) == num(f'AR_QSPI_{q}_EXPRESS') == num(f'AR_QSPI_{q}_SENSE') for q in ('SCK', 'CS', 'IO0', 'IO1', 'IO2', 'IO3')),
      "QSPI flash pins SCK P0.%d CS P0.%d IO0..3 P0.%d/%d/%d/%d = Arduino PIN_QSPI_* on the Express and the Sense" % tuple(d('PIN_QSPI_' + q) for q in ('SCK', 'CS', 'IO0', 'IO1', 'IO2', 'IO3')))
check(facts['AR_FLASH_EXPRESS'] == facts['AR_FLASH_SENSE'] == 'GD25Q16C', "the flash chip Adafruit's variant names for both boards is the GD25Q16C the driver was written for")
check(c('BOOTCFG') == num('BL_CONFIG_ADDR'), "the bootloader's CF2 configuration block at 0xFD800")
check(c('CFG_MAGIC0') == num('BL_CFG_MAGIC0') and c('CFG_MAGIC1') == num('BL_CFG_MAGIC1') and c('CFG_BOARD_ID') == num('BL_CFG_BOOTLOADER_BOARD_ID'), "CF2 magics and the board-id key")
check(c('ID_EXPRESS') == (num('BL_USB_VID_EXPRESS') << 16 | num('BL_UF2_PID_EXPRESS')), "board id of the Express (VID << 16 | UF2 PID)")
check(c('ID_SENSE') == (num('BL_USB_VID_SENSE') << 16 | num('BL_UF2_PID_SENSE')), "board id of the Sense")
check(c('XIP_WINDOW') == syms['__romfs_start'], "board.ad's XIP_WINDOW = the ROM table's address")
doc = open('docs/boards/feather-nrf52840.md').read() if __import__('os').path.exists('docs/boards/feather-nrf52840.md') else ''
check(facts['BL_VOLUME_EXPRESS'] in doc, f"the doc names the bootloader drive {facts['BL_VOLUME_EXPRESS']}")
# The firmware update's numbers: one definition in C (boot/nrf52/fwimage.h),
# copies in Python and Adder; and the flasher's register addresses against
# the Adder drivers' (which check_regs.py checks against Nordic's header).
def cdefs(path):
    d = {}
    for m in re.finditer(r'^#define\s+(\w+)\s+(.+?)\s*(?:/\*.*)?$', open(path).read(), re.M):
        d[m.group(1)] = m.group(2)
    def ev(x, depth=0):
        x = re.sub(r'\b(0x[0-9A-Fa-f]+|\d+)u\b', r'\1', x)
        x = re.sub(r'\b[A-Za-z_]\w*\b', lambda m: '(' + str(ev(d[m.group(0)], depth + 1)) + ')', x)
        return eval(x, {'__builtins__': {}})
    out = {}
    for k, v in d.items():
        try:
            out[k] = ev(v)
        except Exception:
            pass
    return out


def adconst(path):
    return {m.group(1): int(m.group(2), 0) for m in re.finditer(r'^(\w+): \w+ = (0x[0-9A-Fa-f]+|\d+)', open(path).read(), re.M)}


fw = cdefs('boot/nrf52/fwimage.h')
sys.path.insert(0, 'tools')
import hmflash
mk = open('scripts/mkfwimage.py').read()
mkv = lambda name: int(re.search(rf'\b{name}\b[^=\n]*= ([^\n#]+)', mk).group(1).split(',')[0], 0)
check((hmflash.PAGE, hmflash.S0_OFF, hmflash.S0_MAGIC, hmflash.HDR_OFF, hmflash.HDR_MAGIC, hmflash.HDR_VERSION, hmflash.PROTO, hmflash.MAX_PAYLOAD,
       hmflash.MAX_CRCS, hmflash.UNLOCK_KEY, hmflash.FRESH, hmflash.TRYING, hmflash.CONFIRMED, hmflash.W_LEN, hmflash.W_CRC, hmflash.W_TRIED, hmflash.W_CONFIRMED)
      == (fw['FW_PAGE'], fw['FW_S0_OFF'], fw['FW_S0_MAGIC'], fw['FW_HDR_OFF'], fw['FW_HDR_MAGIC'], fw['FW_HDR_VERSION'], fw['FW_PROTO'], fw['FW_MAX_PAYLOAD'],
          fw['FW_MAX_CRCS'], fw['FW_UNLOCK_KEY'], fw['FW_STATE_FRESH'], fw['FW_STATE_TRYING'], fw['FW_STATE_CONFIRMED'], fw['FW_HDR_W_LEN'], fw['FW_HDR_W_CRC'],
          fw['FW_HDR_W_TRIED'], fw['FW_HDR_W_CONFIRMED'])
      and hmflash.SYNC_HOST == fw['FW_SYNC_HOST'].to_bytes(4, 'little') and hmflash.SYNC_DEV == fw['FW_SYNC_DEV'].to_bytes(4, 'little')
      and (hmflash.HELLO, hmflash.CRCS, hmflash.PAGE_CMD, hmflash.ERASE, hmflash.BOOT, hmflash.UNLOCK)
      == tuple(fw['FW_CMD_' + x] for x in ('HELLO', 'CRCS', 'PAGE', 'ERASE', 'BOOT', 'UNLOCK'))
      and [getattr(hmflash, 'E_' + x) for x in ('CRC', 'CMD', 'RANGE', 'ORDER', 'ERASE', 'VERIFY', 'NVMC', 'IMAGE', 'KEY')]
      == [fw['FW_E_' + x] for x in ('CRC', 'CMD', 'RANGE', 'ORDER', 'ERASE', 'VERIFY', 'NVMC', 'IMAGE', 'KEY')]
      and list(hmflash.HI) == [k[6:].lower() for k, v in sorted(((k, v) for k, v in fw.items() if k.startswith('FW_HI_') and k != 'FW_HI_WORDS'), key=lambda kv: kv[1])]
      and (hmflash.BASE_END, hmflash.OVF_START, hmflash.WRITE_END, hmflash.OVF_MAGIC, hmflash.OVF_VERSION, hmflash.OVF_W_CRC, hmflash.OVF_WORDS)
      == (fw['FW_BASE_END'], fw['FW_OVF_START'], fw['FW_WRITE_END'], fw['FW_OVF_MAGIC'], fw['FW_OVF_VERSION'], fw['FW_OVF_W_CRC'], fw['FW_OVF_WORDS']),
      "tools/hmflash.py's protocol and layout numbers are boot/nrf52/fwimage.h's")
check((mkv('S0_SIZE'), mkv('HDR_OFF'), mkv('BASE_END'), mkv('WRITE_END')) == (fw['FW_STAGE0_SIZE'], fw['FW_HDR_OFF'], fw['FW_BASE_END'], fw['FW_WRITE_END'])
      and fw['FW_BASE_END'] == syms['__uf2_limit'] == 0xAD000 and fw['FW_OVF_START'] == fw['FW_BASE_END']
      and fw['FW_STAGE0_SIZE'] == S0 and fw['FW_WDT_SECONDS'] == t[9],
      "scripts/mkfwimage.py's and link.ld's are too (stage-0 size, table offset, the 0xAD000 base limit, the 0xEA000 bound)")
check(fw['FW_WRITE_END'] == 0xEA000 == user_end and fw['FW_WRITE_END'] - fw['FW_OVF_START'] == 0x3D000,
      f"THE BOUND: nothing at or above 0x{fw['FW_WRITE_END']:x} is written = the start of the bootloader's application-data area "
      f"(0x{bl_start:x} - {num('BL_APP_DATA_RESERVED') // 1024} KB, from its sources); the overflow area 0xAD000..0xEA000 is 244 KB")
mo = open('scripts/mkoverflow.py').read()
mov = lambda name: int(re.search(rf'^{name}\b[^=\n]*= ([^\n#]+)', mo, re.M).group(1).split(',')[0], 0)
check((mov('OVF_START'), mov('WRITE_END'), mov('OVF_MAGIC'), int(re.search(r'^OVF_MAGIC, OVF_VERSION = \w+, (\d+)', mo, re.M).group(1)), mov('W_CRC'), mov('OVF_WORDS'), mov('MAX_PROGS'))
      == (fw['FW_OVF_START'], fw['FW_WRITE_END'], fw['FW_OVF_MAGIC'], fw['FW_OVF_VERSION'], fw['FW_OVF_W_CRC'], fw['FW_OVF_WORDS'], fw['FW_OVF_MAX_PROGS']),
      "scripts/mkoverflow.py's overflow numbers are fwimage.h's")
oa = adconst('soc/nrf52/overflow.ad')
check((oa['OVF_START'], oa['OVF_WRITE_END'], oa['OVF_MAGIC'], oa['OVF_VERSION'], oa['OVF_WORDS'], oa['OVF_MAX_PROGS'])
      == (fw['FW_OVF_START'], fw['FW_WRITE_END'], fw['FW_OVF_MAGIC'], fw['FW_OVF_VERSION'], fw['FW_OVF_WORDS'], fw['FW_OVF_MAX_PROGS']),
      "soc/nrf52/overflow.ad's (the kernel's check of the part) are too")
ad = adconst('soc/nrf52/fwupdate.ad')
check((ad['FW_S0_OFF'], ad['FW_S0_MAGIC'], ad['FW_HDR_OFF'], ad['FW_MODE_UPDATE'], ad['FW_MODE_CONFIRM'], ad['FW_HDR_W_CONFIRMED'])
      == (fw['FW_S0_OFF'], fw['FW_S0_MAGIC'], fw['FW_HDR_OFF'], fw['FW_MODE_UPDATE'], fw['FW_MODE_CONFIRM'], fw['FW_HDR_W_CONFIRMED']),
      "soc/nrf52/fwupdate.ad's are too")
halt = open('user/progs/halt.ad').read()
check(f"code = {ad['FW_HALT_UPDATE']}\n" in halt and f"code = {ad['FW_HALT_CONFIRM']}\n" in halt, "`halt fwupdate` and `halt fwconfirm` send the codes the board acts on")
flc = cdefs('boot/nrf52/flasher.c')
hw = cdefs('boot/nrf52/hw_nrf52.h')
soc = adconst('soc/nrf52840/soc.ad')
ua = adconst('soc/nrf52/uarte_onebyte.ad')
gp = adconst('soc/nrf52/gpio.ad')
nv, wd = ad['FW_NVMC_BASE'], ad['FW_WDT_BASE']
check((flc['NVMC_READY'], flc['NVMC_CONFIG'], flc['NVMC_ERASEPAGE'], flc['NVMC_ICACHECNF'], flc['NVMC_REN'], flc['NVMC_WEN'], flc['NVMC_EEN'])
      == (nv + ad['FW_NVMC_READY'], nv + ad['FW_NVMC_CONFIG'], nv + ad['FW_NVMC_ERASEPAGE'], nv + ad['FW_NVMC_ICACHECNF'], ad['FW_NVMC_REN'], ad['FW_NVMC_WEN'], ad['FW_NVMC_EEN'])
      and nv == soc['NVMC_BASE']
      and (flc['WDT_TASKS_START'], flc['WDT_RUNSTATUS'], flc['WDT_CRV'], flc['WDT_CONFIG'], flc['WDT_RR0'], flc['WDT_RELOAD'])
      == (wd + ad['FW_WDT_TASKS_START'], wd + ad['FW_WDT_RUNSTATUS'], wd + ad['FW_WDT_CRV'], wd + ad['FW_WDT_CONFIG'], wd + ad['FW_WDT_RR0'], ad['FW_WDT_RELOAD'])
      and (flc['AIRCR'], flc['AIRCR_RESET']) == (soc['AIRCR'], soc['AIRCR_SYSRESETREQ']),
      "flasher.c's NVMC, WDT and reset register numbers = the Adder constants that check_regs.py checks against Nordic's header")
u = soc['UARTE0_BASE']
pairs = [('U_STARTRX', 'UARTE_TASKS_STARTRX'), ('U_STOPRX', 'UARTE_TASKS_STOPRX'), ('U_STARTTX', 'UARTE_TASKS_STARTTX'), ('U_STOPTX', 'UARTE_TASKS_STOPTX'),
         ('U_EV_ENDRX', 'UARTE_EVENTS_ENDRX'), ('U_EV_ENDTX', 'UARTE_EVENTS_ENDTX'), ('U_EV_ERROR', 'UARTE_EVENTS_ERROR'), ('U_EV_RXTO', 'UARTE_EVENTS_RXTO'),
         ('U_EV_TXSTOPPED', 'UARTE_EVENTS_TXSTOPPED'), ('U_SHORTS', 'UARTE_SHORTS'), ('U_INTENCLR', 'UARTE_INTENCLR'), ('U_ERRORSRC', 'UARTE_ERRORSRC'),
         ('U_ENABLE', 'UARTE_ENABLE'), ('U_PSEL_RTS', 'UARTE_PSEL_RTS'), ('U_PSEL_TXD', 'UARTE_PSEL_TXD'), ('U_PSEL_CTS', 'UARTE_PSEL_CTS'),
         ('U_PSEL_RXD', 'UARTE_PSEL_RXD'), ('U_BAUDRATE', 'UARTE_BAUDRATE'), ('U_RXD_PTR', 'UARTE_RXD_PTR'), ('U_RXD_MAXCNT', 'UARTE_RXD_MAXCNT'),
         ('U_TXD_PTR', 'UARTE_TXD_PTR'), ('U_TXD_MAXCNT', 'UARTE_TXD_MAXCNT'), ('U_CONFIG', 'UARTE_CONFIG')]
check(hw['UARTE0'] == u and all(hw[a] == u + ua[b] for a, b in pairs) and hw['U_BAUD_115200'] == ua['UARTE_BAUD_115200'],
      f"hw_nrf52.h's {len(pairs)} UARTE registers and the 115200 divisor = soc/nrf52/uarte_onebyte.ad's")
p0, p1 = soc['P0_BASE'], soc['P1_BASE']
check((hw['P0_OUTSET'], hw['P0_PIN_CNF0'], hw['P1_OUT'], hw['P1_OUTSET'], hw['P1_OUTCLR'], hw['P1_PIN_CNF0'])
      == (p0 + gp['GPIO_OUTSET'], p0 + gp['GPIO_PIN_CNF0'], p1 + gp['GPIO_OUT'], p1 + gp['GPIO_OUTSET'], p1 + gp['GPIO_OUTCLR'], p1 + gp['GPIO_PIN_CNF0'])
      and (hw['CLOCK_HFCLKSTART'], hw['CLOCK_EV_HFCLKSTARTED'], hw['CLOCK_HFCLKSTAT'])
      == (soc['CLOCK_BASE'] + soc['CLOCK_TASKS_HFCLKSTART'], soc['CLOCK_BASE'] + soc['CLOCK_EVENTS_HFCLKSTARTED'], soc['CLOCK_BASE'] + soc['CLOCK_HFCLKSTAT'])
      and (hw['PIN_TX'], hw['PIN_RX'], hw['LED_EXPRESS'] + 32, hw['LED_SENSE'] + 32, hw['BOOTCFG']) == (c('PIN_TX'), c('PIN_RX'), c('PIN_LED_EXPRESS'), c('PIN_LED_SENSE'), c('BOOTCFG')),
      "hw_nrf52.h's GPIO and clock registers, the TX, RX and LED pins and the bootloader's configuration address = the kernel's")
# ---- the overflow part (docs/update.md, "The overflow part") --------------
import os
ovf = open(f'{B}/hmicro-overflow.bin', 'rb').read()
OS, WE = fw['FW_OVF_START'], fw['FW_WRITE_END']
oh = struct.unpack_from('<8I', ovf, 0)
ocrc = zlib.crc32(ovf[16:], zlib.crc32(ovf[:12])) & 0xFFFFFFFF
check(oh[0] == fw['FW_OVF_MAGIC'] and oh[1] == fw['FW_OVF_VERSION'] and oh[2] == len(ovf) and len(ovf) % 8 == 0 and OS + len(ovf) <= WE,
      f"hmicro-overflow.bin: header magic, version {oh[1]}, length {oh[2]} = the file; 0x{OS:x}..0x{OS + len(ovf):x}, "
      f"{len(ovf)} of the area's {WE - OS} bytes, ending below the bound 0x{WE:x}")
check(oh[3] == ocrc and oh[4] == h[3] and oh[5] == h[2],
      f"its CRC {oh[3]:08x} is that of the part without the CRC word; it names this base image (CRC {oh[4]:08x}, length {oh[5]}), as the kernel requires")
ohex = {}
base = 0
for line in open(f'{B}/hmicro-overflow.hex'):
    r = bytes.fromhex(line.strip()[1:])
    c_, a_, t_ = r[0], (r[1] << 8) | r[2], r[3]
    if t_ == 0:
        for i in range(c_):
            ohex[base + a_ + i] = r[4 + i]
    elif t_ == 4:
        base = int.from_bytes(r[4:6], 'big') << 16
check(min(ohex) == OS and max(ohex) + 1 == OS + len(ovf) and bytes(ohex[a] for a in range(OS, OS + len(ovf))) == ovf,
      "hmicro-overflow.hex holds the same bytes at 0xAD000")
names, sound = [], True
toff, cnt = oh[6], oh[7]
tab_end = toff + 16 * cnt
for i in range(cnt):
    na, da, sz, z = struct.unpack_from('<4I', ovf, toff + 16 * i)
    nm = ovf[na - OS:ovf.index(b'\0', na - OS)].decode() if OS + tab_end <= na < OS + len(ovf) else '?'
    names.append(nm)
    if not (OS + tab_end <= da and da % 8 == 0 and da + sz <= OS + len(ovf) and z == 0 and nm != '?'
            and ovf[da - OS:da - OS + sz] == open(f'{B}/user/{nm}', 'rb').read()):
        sound = False
check(sound and 0 < cnt <= fw['FW_OVF_MAX_PROGS'] and toff == 32,
      f"its program table: {cnt} entries, each name and file inside the part, every file on an 8-byte boundary and identical to build/.../user/NAME")
rom = re.findall(r'^\.Lname\d+: \.asciz "([^"]+)"', open(f'{B}/romfs.S').read(), re.M)
pb = re.search(r'^PROGS_BASE := (.+)$', open('boards/feather_nrf52840/board.mk').read(), re.M).group(1).split()
progs = sorted(f for f in os.listdir(f'{B}/user') if '.' not in f and os.path.isfile(f'{B}/user/{f}'))
check(sorted(rom) == sorted(pb) and not set(rom) & set(names) and sorted(rom + names) == progs,
      f"the base's /bin holds exactly PROGS_BASE ({len(rom)}: {' '.join(rom)}), the overflow the other {len(names)}; none in both, none missing")
check({'hamsh', 'halt', 'ls', 'cat'} <= set(rom), "the shell, halt (which starts an update), ls and cat stay in the base: usable without the overflow part")
moved = sum(os.path.getsize(f'{B}/user/{x}') for x in names)
print(f"  moved to the overflow part: {len(names)} programs, {moved} bytes of files; base /bin {syms['__romfs_end'] - syms['__romfs_start']} bytes")
xhi = OS + len(ovf)
win = 256
while not ((rlo - (rlo & ~(win - 1))) % (win // 8) == 0 and xhi <= (rlo & ~(win - 1)) + win):
    win <<= 1
wbase = rlo & ~(win - 1)
first, last = (rlo - wbase) // (win // 8), -(-(xhi - wbase) // (win // 8))
check(wbase + first * (win // 8) == rlo and syms['__text_end'] <= rlo and wbase + last * (win // 8) <= 0xE0000,
      f"with the overflow part used, the /bin MPU region is {win // 1024} KB at 0x{wbase:x}, sub-regions {first}..{last - 1} "
      f"(0x{wbase + first * win // 8:x}..0x{wbase + last * win // 8:x}): no kernel code, and not the bootloader (0xF4000) either")
print(f"check_image: {n} checks, {fails} failures")
sys.exit(fails)
