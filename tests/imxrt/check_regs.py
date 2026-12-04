#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""Every register constant of the i.MX RT Adder code against NXP's device header.

    python3 -I tests/imxrt/check_regs.py HEADER_DIR [--compare RT1176_DIR]

HEADER_DIR holds MIMXRT1062.h and fsl_clock.h (third_party/nxp-mcux-rt1062).
Every global of the form `NAME: uintNN = value` with an upper-case NAME in
soc/imxrt/*.ad, soc/imxrt1062/*.ad and boards/teensy41/board.ad must be one of
    <PERIPH>_BASE        == the header's <PERIPH>_BASE
    <PERIPH>_IRQ         == IRQn_Type <PERIPH>_IRQn
    <IP>_<REG>           == offsetof(<IP>_Type, <REG>)   (computed from the struct)
    <IP>_<REG>_<FIELD>   == <IP>_<REG>_<FIELD>_MASK
    <..>_SHIFT           == the header's macro of the same name
    CCM_GATE_* # kCLOCK_X == fsl_clock.h's clock_ip_name_t encoding of kCLOCK_X
or carry `# unchecked: <reason>` (architecture registers, driver policy,
reference-manual facts not in the header).  A constant that is neither is a
failure, as is any mismatch.
--compare: the constants of soc/imxrt/ (the IP blocks the RT1062 and RT1170
share) are also looked up in the RT1176 header; differences are listed (not
failures: they are what a BOARD=hackpad port must change).
Also printed: NXP's documented values of the mux fields the clock report
decodes, next to the decoding in soc/imxrt1062/soc.ad.
"""
import os, re, sys, glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import devheader  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
fails = 0
def ok(m): print('[regs] ok: ' + m)
def bad(m):
    global fails
    fails += 1
    print('[regs] FAIL: ' + m)

CONST = re.compile(r'^([A-Z][A-Z0-9_]*)\s*:\s*(?:uint64|uint32|int32|uint16|uint8)\s*=\s*(-?0x[0-9A-Fa-f]+|-?\d+)\s*(#.*)?$')

def constants(path):
    out = []
    for i, line in enumerate(open(path), 1):
        m = CONST.match(line.rstrip())
        if m:
            out.append((m.group(1), int(m.group(2), 0), (m.group(3) or ''), i))
    return out

def tcd_members(header_path):
    """The eDMA's TCD[32] members (devheader does not parse the nested
    struct array): name -> offset of TCD[0], from NXP's "array offset" comments."""
    txt = open(header_path).read()
    a = txt.index('typedef struct {', txt.index('/** DMA - Register Layout Typedef */'))
    b = txt.index('} TCD[32];', a)
    out = {}
    for m in re.finditer(r'__IO u?int(?:8|16|32)_t (\w+);\s+/\*\*<[^*]*?array offset: (0x[0-9A-F]+), array step: 0x20', txt[a:b]):
        out[m.group(1)] = int(m.group(2), 16)
    return out

def dma_requests(header_path):
    """dma_request_source_t: kDmaRequestMuxX -> source number (the 0x100 is NXP's tag)."""
    return dict((m.group(1), int(m.group(2))) for m in re.finditer(r'(kDmaRequestMux\w+)\s*=\s*(\d+)\|0x100U', open(header_path).read()))

TCD = {}
DMAREQ = {}

def resolve(h, gates, name, val, comment):
    """-> (kind, expected) or None if the header does not know the name."""
    if name.startswith('DMA_TCD_') and name[len('DMA_TCD_'):] in TCD:
        return ('offset DMA_Type.TCD[0].' + name[len('DMA_TCD_'):], TCD[name[len('DMA_TCD_'):]])
    if name.startswith('DMA_SRC_'):
        g = re.search(r'#\s*(kDmaRequestMux\w+)', comment)
        if not g or g.group(1) not in DMAREQ:
            return ('dmareq', None)
        return ('dmareq ' + g.group(1), DMAREQ[g.group(1)])
    if name.startswith('CCM_GATE_'):
        g = re.search(r'#\s*(kCLOCK_\w+)', comment)
        if not g or g.group(1) not in gates:
            return ('gate', None)
        ccgr, shift = gates[g.group(1)]
        return ('gate ' + g.group(1), (ccgr << 8) | shift)
    if name.endswith('_BASE') and name in h.macros:
        return ('base', h.macros[name])
    if name.endswith('_IRQ') and name + 'n' in h.irqs:
        return ('irq', h.irqs[name + 'n'])
    if name.endswith('_SHIFT') and name in h.macros:
        return ('shift', h.macros[name])
    if name + '_MASK' in h.macros:
        return ('mask', h.macros[name + '_MASK'])
    for s in sorted(h.structs, key=len, reverse=True):
        if name.startswith(s + '_') and name[len(s) + 1:] in h.structs[s]:
            return ('offset %s_Type.%s' % (s, name[len(s) + 1:]), h.structs[s][name[len(s) + 1:]][0])
    return None

def h_irq(h, name):
    return h.irqs.get(name)

def main(argv):
    hdir = argv[1]
    cmp_dir = argv[argv.index('--compare') + 1] if '--compare' in argv else None
    h = devheader.DeviceHeader(os.path.join(hdir, 'MIMXRT1062.h'))
    TCD.update(tcd_members(os.path.join(hdir, 'MIMXRT1062.h')))
    DMAREQ.update(dma_requests(os.path.join(hdir, 'MIMXRT1062.h')))
    if len(TCD) == 15 and TCD.get('BITER_ELINKNO') == 0x101E and DMAREQ.get('kDmaRequestMuxSai3Tx') == 84:
        ok('MIMXRT1062.h: the eDMA TCD\'s %d members and %d DMA request sources read' % (len(TCD), len(DMAREQ)))
    else:
        bad('MIMXRT1062.h: TCD members %s, %d DMA request sources' % (sorted(TCD), len(DMAREQ)))
    gates = devheader.clock_gates(os.path.join(hdir, 'fsl_clock.h'))
    if h.offset_comment_mismatches:
        bad('the header\'s own offset comments disagree with its structs: %s' % h.offset_comment_mismatches[:5])
    else:
        ok('MIMXRT1062.h: %d structs parsed, every member offset agrees with NXP\'s "offset:" comment' % len(h.structs))
    files = sorted(glob.glob(os.path.join(ROOT, 'soc/imxrt/*.ad')) + glob.glob(os.path.join(ROOT, 'soc/imxrt1062/*.ad')) + [os.path.join(ROOT, 'boards/teensy41/board.ad')])
    counts = {}
    unchecked = []
    for f in files:
        rel = os.path.relpath(f, ROOT)
        for name, val, comment, line in constants(f):
            if comment.startswith('# pad:'):
                counts['pad (check_pins.py)'] = counts.get('pad (check_pins.py)', 0) + 1
                continue
            if '# unchecked:' in comment:
                reason = comment.split('# unchecked:', 1)[1].strip()
                if not reason:
                    bad('%s:%d %s: "unchecked" without a reason' % (rel, line, name))
                unchecked.append((rel, name, reason))
                continue
            r = resolve(h, gates, name, val, comment)
            if r is None:
                bad('%s:%d %s = 0x%X: not in MIMXRT1062.h (and not marked unchecked)' % (rel, line, name, val))
                continue
            kind, exp = r
            if exp is None:
                bad('%s:%d %s: its comment names no kCLOCK_ of fsl_clock.h / kDmaRequestMux of MIMXRT1062.h' % (rel, line, name))
            elif (val & 0xFFFFFFFF) != (exp & 0xFFFFFFFF):
                bad('%s:%d %s = 0x%X, but the header says 0x%X (%s)' % (rel, line, name, val, exp, kind))
            else:
                k = kind.split()[0]
                counts[k] = counts.get(k, 0) + 1
    ok('constants matching the header: ' + ', '.join('%d %s' % (v, k) for k, v in sorted(counts.items())))
    ok('%d constants marked unchecked, each with a reason (listed in the log)' % len(unchecked))
    for rel, name, reason in unchecked:
        print('    unchecked  %-34s %-28s %s' % (name, rel, reason))
    nvec = h.macros.get('NUMBER_OF_INT_VECTORS')
    soc = open(os.path.join(ROOT, 'soc/imxrt1062/soc.ad')).read()
    m = re.search(r'IMXRT1062_IRQS: uint32 = (\d+)', soc)
    if m and nvec and int(m.group(1)) == nvec - 16:
        ok('IMXRT1062_IRQS %s = NUMBER_OF_INT_VECTORS %d - 16' % (m.group(1), nvec))
    else:
        bad('IMXRT1062_IRQS does not match NUMBER_OF_INT_VECTORS')
    # The interrupt part of the vector table, expanded: every entry after
    # the SysTick one, `.rept N` blocks counted N times.  Its length must be
    # the header's, and each named handler must sit at its IRQn.
    vec = open(os.path.join(ROOT, 'boards/teensy41/vectors.S')).read()
    body = vec.split('systick_handler', 1)[1].split('.size hmicro_vectors', 1)[0]
    irqs = []
    rep = None
    for line in body.splitlines()[1:]:
        t = line.split('/*')[0].strip()
        m = re.match(r'\.rept\s+(\d+)', t)
        if m:
            rep = (int(m.group(1)), [])
        elif t == '.endr':
            irqs += rep[1] * rep[0]
            rep = None
        elif t.startswith('.word'):
            names = [w.strip() for w in t[5:].split(',')]
            (rep[1] if rep else irqs).extend(names)
    if nvec and len(irqs) == nvec - 16:
        ok('vectors.S has %d interrupt entries' % len(irqs))
    else:
        bad('vectors.S has %d interrupt entries, the header %s' % (len(irqs), nvec and nvec - 16))
    for handler, irqn in (('uart0_rx_handler', 'LPUART6_IRQn'), ('board_gpt1_handler', 'GPT1_IRQn'), ('dma0_irq_handler', 'DMA0_DMA16_IRQn'), ('board_usb1_handler', 'USB_OTG1_IRQn')):
        at = [i for i, n in enumerate(irqs) if n == handler]
        if at == [h.irqs.get(irqn)]:
            ok('vectors.S: %s at IRQ %d = %s' % (handler, at[0], irqn))
        else:
            bad('vectors.S: %s at %s, %s is %s' % (handler, at, irqn, h.irqs.get(irqn)))
    print('[regs] NXP\'s documented values of the mux fields soc/imxrt1062/soc.ad decodes:')
    for f in ['CCM_CBCDR_PERIPH_CLK_SEL', 'CCM_CBCMR_PRE_PERIPH_CLK_SEL', 'CCM_CBCMR_PERIPH_CLK2_SEL', 'CCM_CSCMR1_PERCLK_CLK_SEL', 'CCM_CSCDR1_UART_CLK_SEL', 'CCM_CSCDR2_LPI2C_CLK_SEL', 'CCM_CBCMR_LPSPI_CLK_SEL', 'CCM_CSCMR1_USDHC1_CLK_SEL', 'CCM_CSCMR1_FLEXSPI_CLK_SEL']:
        doc = devheader.field_doc(h, f)
        print('    %-30s %s' % (f, '; '.join('%d: %s' % (k, v.replace('derive clock from ', '')) for k, v in sorted(doc.items()))))
    if cmp_dir:
        h2 = devheader.DeviceHeader(os.path.join(cmp_dir, 'MIMXRT1176_cm7.h'))
        same, diff, missing = 0, [], []
        for f in sorted(glob.glob(os.path.join(ROOT, 'soc/imxrt/*.ad'))):
            for name, val, comment, line in constants(f):
                if '# unchecked:' in comment:
                    continue
                r = resolve(h2, {}, name, val, comment)
                if r is None:
                    missing.append(name)
                elif (r[1] & 0xFFFFFFFF) == (val & 0xFFFFFFFF):
                    same += 1
                else:
                    diff.append('%s: RT1062 0x%X, RT1176 0x%X' % (name, val, r[1]))
        print('[regs] RT1176 (MIMXRT1176_cm7.h) against the shared IP drivers (soc/imxrt/): %d identical, %d different, %d not found' % (same, len(diff), len(missing)))
        for d in diff:
            print('    differs    ' + d)
        for n_ in missing:
            print('    not found  ' + n_)
        for ip in ('LPUART', 'LPI2C', 'LPSPI', 'GPIO', 'USDHC'):
            a, b = h.structs.get(ip, {}), h2.structs.get(ip, {})
            extra = sorted(set(b) - set(a)); gone = sorted(set(a) - set(b))
            moved = sorted(k for k in set(a) & set(b) if a[k][0] != b[k][0])
            print('    %-6s registers: RT1176 adds %s; lacks %s; moved %s' % (ip, extra or '-', gone or '-', moved or '-'))
    print('[regs] %d failures' % fails)
    return fails

if __name__ == '__main__':
    sys.exit(main(sys.argv))
