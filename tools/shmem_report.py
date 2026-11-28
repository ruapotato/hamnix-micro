#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""shmem_report.py [--md] [--min N] HAMSH.elf CONSOLE.txt [CONSOLE.txt ...]

What the shell's static data was used for in one or more sessions of a
shell built with `make SHMEM_STAT=1` (lib/shmemstat_on.ad).  Each console
log holds one or more "[shmem]" reports: the counters' peaks and a map of
which 4-byte words of .data/.bss are not zero.  With the symbol table of
the (unstripped) ELF file that gives, for every static object: its size
and the end of the last word in it that was ever non-zero.  Over several
logs (or several reports in one log) the largest value counts.

--min N   list objects of at least N bytes (default 64); smaller ones are
          summed in one line
--md      a Markdown table
"""
import re, subprocess, sys

args = sys.argv[1:]
md = '--md' in args
if md:
    args.remove('--md')
minsz = 64
if '--min' in args:
    i = args.index('--min'); minsz = int(args[i + 1]); del args[i:i + 2]
if len(args) < 2:
    sys.exit(__doc__)
elf, logs = args[0], args[1:]

syms = []            # (addr, size, name)
named = {}
for line in subprocess.run(['llvm-nm', '-S', elf], capture_output=True, text=True, check=True).stdout.splitlines():
    f = line.split()
    if len(f) == 4 and f[2] in 'bBdD':
        syms.append((int(f[0], 16), int(f[1], 16), f[3]))
    if len(f) >= 3:
        named[f[-1]] = int(f[0], 16)
data_start, heap_start = named['__data_start'], named['__heap_start']
syms.sort()

peaks = {}
used = {}            # name -> bytes
reports = 0
stacks = []
for log in logs:
    lines = open(log, errors='replace').read().splitlines()
    i = 0
    while i < len(lines):
        m = re.search(r'\[shmem\] peak (.*)', lines[i])
        if not m:
            i += 1
            continue
        pk = dict((k, int(v)) for k, v in re.findall(r'(\w+)=(\d+)', m.group(1)))
        runs, rng, j, st = [], None, i + 1, []
        while j < len(lines) and '[shmem] end' not in lines[j]:
            mm = re.search(r'\[shmem\] peak (.*)', lines[j])
            if mm:
                pk.update((k, int(v)) for k, v in re.findall(r'(\w+)=(\d+)', mm.group(1)))
            mm = re.search(r'\[shmem\] range (\d+) (\d+)', lines[j])
            if mm:
                rng = (int(mm.group(1)), int(mm.group(2)))
            mm = re.search(r'\[shmem\] m((?: \d+)+)', lines[j])
            if mm:
                runs += [int(x) for x in mm.group(1).split()]
            if re.match(r'\s*\d+\s+\d+\s+\d+\s+\d+\s+\d+ \S', lines[j]) or 'user stack' in lines[j]:
                st.append(lines[j])
            j += 1
        i = j + 1
        if rng is None or j >= len(lines):
            continue                      # a report cut short
        nwords = (rng[1] - rng[0]) // 4
        if sum(runs) != nwords or rng[1] - rng[0] != heap_start - data_start:
            print(f'{log}: a report does not fit this ELF file (map of {sum(runs)} words, range of {nwords}, ELF {(heap_start - data_start) // 4}); skipped', file=sys.stderr)
            continue
        reports += 1
        stacks = st or stacks
        for k, v in pk.items():
            peaks[k] = max(peaks.get(k, 0), v)
        # the non-zero word ranges, as offsets from __data_start
        nz, pos, zero = [], 0, True
        for r in runs:
            if not zero and r:
                nz.append((pos * 4, (pos + r) * 4))
            pos += r
            zero = not zero
        k = 0
        for addr, size, name in syms:
            lo, hi = addr - data_start, addr - data_start + size
            top = 0
            while k < len(nz) and nz[k][1] <= lo:
                k += 1
            kk = k
            while kk < len(nz) and nz[kk][0] < hi:
                top = max(top, min(nz[kk][1], hi) - lo)
                kk += 1
            used[name] = max(used.get(name, 0), top)
if reports == 0:
    sys.exit('no complete [shmem] report in ' + ' '.join(logs))

rows = sorted(((size, name) for _, size, name in syms), reverse=True)
total = sum(s for s, _ in rows)
small = [(s, n) for s, n in rows if s < minsz]
big = [(s, n) for s, n in rows if s >= minsz]
short = lambda n: re.sub(r'^user_hamnix_hamsh__|^lib_\w+?__', '', n)
print(f'{elf}: .data+.bss {heap_start - data_start} bytes in {len(rows)} objects; {reports} report(s) from {len(logs)} log(s)')
print('counters, highest value reached: ' + ' '.join(f'{k}={v}' for k, v in peaks.items()))
if md:
    print('\n| Object | Size | Last byte used |\n|--|--:|--:|')
    for s, n in big:
        print(f'| `{short(n)}` | {s} | {used.get(n, 0)} |')
    print(f'| {len(small)} objects under {minsz} bytes | {sum(s for s, _ in small)} | {sum(used.get(n, 0) for _, n in small)} |')
    print(f'| **all** | **{total}** | **{sum(used.values())}** |')
else:
    print(f'{"object":34} {"size":>8} {"used":>8}')
    for s, n in big:
        print(f'{short(n):34} {s:8} {used.get(n, 0):8}')
    print(f'{str(len(small)) + " objects under " + str(minsz) + " bytes":34} {sum(s for s, _ in small):8} {sum(used.get(n, 0) for _, n in small):8}')
    print(f'{"all":34} {total:8} {sum(used.values()):8}')
for l in stacks:
    print(l)
