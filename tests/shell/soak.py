#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""soak.py ELF OUTDIR [ROUNDS [SEED [KIND]]]     (KIND: qemu, qemu-m4)

A long session for leaks and for state that goes wrong slowly.  A pool of
jobs (each a few commands that clean up after themselves: loops, lists,
strings, functions, pipelines, sort, files copied and removed, a script
sourced, aliases, a private namespace, a 9P server mounted and gone,
background jobs, processes that end while /proc is being read, a service,
vi, the editing keys) is run ROUNDS times, every round in another order
(SEED).  At the end of every round: `arenas`, /proc/meminfo, the shell's
line of `ps`.  Then:

  * no fault, no restarted shell, no command that did not come back;
  * every command printed, in every round, what it printed in the first;
  * from round 2 on, the shell's heap at the prompt stays within a quarter of its
    lowest and the kernel's free heap (in kB) does not go down:
    nothing grows from round to round.

Exit status 0 when all of that holds."""
import os, random, re, subprocess, sys

elf, outdir = sys.argv[1], sys.argv[2]
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 6
seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
kind = sys.argv[5] if len(sys.argv) > 5 else "qemu"
here = os.path.dirname(os.path.abspath(__file__))
os.makedirs(outdir, exist_ok=True)

POOL = {
 "loop": ["t = 0 ; for i in range(300) { t = t + i } ; echo L1 $t",
          "k = 0 ; while k < 200 { k = k + 1 } ; echo L2 $k"],
 "lists": ["x = [i * i for i in range(200)] ; n = len(x) ; echo C1 $n $(x[199])",
           "x = sorted([9, 3, 7, 1, 8, 2, 6, 4, 5, 0] * 20) ; n = len(x) ; echo R2 $n $(x[0]) $(x[199]) ; x = 0",
           "d = {} ; for i in range(100) { d[i] = i * 2 } ; n = len(d) ; echo D1 $n ; d = 0"],
 "strings": ['s = "ab" * 400 ; n = len(s) ; echo S1 $n ; s = 0',
             'x = "-".join([str(i) for i in range(120)]) ; n = len(x) ; echo S2 $n ; x = 0',
             'x = "The quick brown fox".upper().replace("QUICK", "slow").split(" ") ; echo S3 $x'],
 "functions": ["def f1(n) { if n == 0 { return 0 } ; return f1(n - 1) + 1 } ; r = f1(10) ; echo F1 $r",
               "def f2(a, b) { l = [a * i for i in range(b)] ; return sum(l) } ; r = f2(3, 100) ; echo F2 $r",
               "r = (lambda v: v * 7)(6) ; echo F3 $r",
               "r = f1(40)", "echo after too deep $status"],
 "capture": ["x = $(seq 1 400) ; n = len(x) ; echo CAP $n ; x = 0",
             "echo /bin/*e* /bin/s* /bin/[a-m]* | wc -w"],
 "pipes": ["ls /bin | sort | uniq | grep -v flash | wc -l",
           "seq 1 200 | grep 1 | sort -r | head -30 | tr 0-9 a-j | wc",
           "seq 1 2000 | sort -r | head -3", "seq 1 500 | sort -n | tail -1"],
 "files": ["mkdir /tmp/t1 ; mkdir /tmp/t1/a ; echo leaf > /tmp/t1/a/leaf ; seq 1 300 > /tmp/t1/top",
           "cp -r /tmp/t1 /tmp/t2 ; cat /tmp/t2/a/leaf ; cat /tmp/t2/top | wc -l",
           "mv /tmp/t2/top /tmp/t2/moved ; grep -c 1 /tmp/t2/moved ; ls /tmp/t2",
           "rm /tmp/t2/a/leaf /tmp/t2/moved /tmp/t1/a/leaf /tmp/t1/top", "rm /tmp/t2/a /tmp/t1/a", "rm /tmp/t2 /tmp/t1",
           "ls /tmp"],
 "script": ["for i in range(80) { echo 'x = x + 1' >> /tmp/sc.hsh }",
            "x = 0 ; source /tmp/sc.hsh ; echo SRC $x", "rm /tmp/sc.hsh"],
 "alias-env": ["alias sk='echo aliased' ; sk one ; unalias sk",
               "export SKV=exported ; /bin/echo $SKV ; unset SKV ; echo \"[$SKV]\""],
 "namespace": ["mkdir /tmp/nb ; cat /bin/hello > /tmp/nb/seq",
               "ns { bind -b /tmp/nb /bin ; seq 3 }", "seq 3",
               "ns clean { bind '#r' /bin ; ls / }",
               "rm /tmp/nb/seq", "rm /tmp/nb"],
 "ninep": ["mkdir /tmp/ex ; echo one > /tmp/ex/a", "!nout", "exportfs -s ex /tmp/ex &",
           # (the server posts /srv/ex a moment after it starts: wait for it)
           "!nout", "import time ; n = 0 ; while 'ex' not in $(ls /srv).lines and n < 50 { time.sleep_ms(100) ; n += 1 }",
           "mount /srv/ex /n/ex", "cat /n/ex/a", "echo through 9P > /n/ex/new ; cat /tmp/ex/new",
           "echo f > /n/ex/f1 ; echo f > /n/ex/f2 ; echo f > /n/ex/f3", "ls /n/ex | wc -l", "unmount /n/ex", "!nout", "rm /srv/ex",
           "!gsleep 1", "!nout", "echo server gone", "rm /tmp/ex/f1 /tmp/ex/f2 /tmp/ex/f3",
           "rm /tmp/ex/a /tmp/ex/new", "rm /tmp/ex"],
 "jobs": ["!nout", "sleep 0.3 &", "!nout", "sleep 0.3 &", "!nout", "sleep 0.3 &", "!nout", "wait", "!nout", "echo jobs reported", "jobs"],
 # processes that end while /proc is read; many made and gone
 "procs": ["!nout", "for i in range(12) { hello > /dev/null & ; ps > /dev/null ; cat /proc/tasks > /dev/null }",
           "!nout", "wait", "!nout", "echo jobs reported",
           "for i in range(25) { hello > /dev/null }", "echo procs done $status",
           # (the process to kill sleeps a minute, not 5 s: 5 s of the PC's
           # time is little for the three commands before the kill on a
           # loaded PC, and a sleep that has ended by itself prints its
           # "Done" at the kill's line.  And the kill's own output is not
           # compared, only its status: the shell reports the job's end at
           # that line or at a later one, by how the PC's load cut the
           # processor's time between the shell and the dying process)
           "!nout", "sleep 60 &",
           "p = $(ps | grep sleep | head -1 | tr -s ' ' | cut -d ' ' -f 2)",
           "cat /proc/$p/ns | wc -l", "!nout", "echo kill > /proc/$p/ctl", "!gsleep 0.3",
           "!nout", "cat /proc/$p/ns", "!nout", "cat /proc/$p/status", "!nout", "echo x > /proc/$p/note",
           "wait", "!nout", "echo jobs reported"],
 "service": [ "echo \"name: nap\" > /etc/services.d/nap.svc",
             "echo \"exec: /bin/sleep 100\" >> /etc/services.d/nap.svc",
             "!mask", "svc start nap", "!mask", "svc status", "!mask", "svc stop nap", "rm /etc/services.d/nap.svc"],
 "vi": ["seq 1 120 > /tmp/vf", "!nowait vi /tmp/vf", "!sleep 0.7", "!keys Gonew last line\\e", "!keys :wq\\r",
        "!sleep 0.7", "cat /tmp/vf | tail -1", "cat /tmp/vf | wc -l", "rm /tmp/vf"],
 "keys": ["!keys ec\\tho tab completed\\r", "!keys \\x12tab comp\\r",
          "!keys echo one two\\x17\\x17\\x01\\x0bechoed\\r", "echo editor done"],
 "errors": ["cat /nonexistent", "nosuchcommand", "x = 1 / 0", "x = [1, 2", "echo recovered $status"],
}
END = ["wait", "!nout", "echo round end", "arenas", "cat /proc/meminfo", "ps | grep hamsh"]

rnd = random.Random(seed)
names = sorted(POOL)
lines = ["!limit 40", "!nout", "mkdir /etc/services.d"]
plan = [(-1, "SETUP", 0, "mkdir /etc/services.d")]   # (round, job, index in job, command) for every marked command
for r in range(rounds):
    order = names[:]
    if r: rnd.shuffle(order)
    for job in order + ["END"]:
        cmds = END if job == "END" else POOL[job]
        i = 0
        for c in cmds:
            lines.append(c)
            if not c.startswith("!"):
                plan.append((r, job, i, c)); i += 1
lines.append("echo soak-end")
ses = os.path.join(outdir, "soak.ses"); out = os.path.join(outdir, "soak.out")
open(ses, "w").write("\n".join(lines) + "\n")
rc = subprocess.call(["bash", os.path.join(here, "diff", "emu.sh"), kind, elf, ses, out])

blocks = []; cur = []
for l in open(out, errors="replace").read().split("\n"):
    cur.append(l)
    if l.startswith("--- "):
        blocks.append(cur); cur = []
text = open(out, errors="replace").read()
bad = []
m = re.search(r"\*\*\* Hamnix Micro[^\n]*|init: the shell[^\n]*", text)
if m: bad.append("a fault or a restarted shell: " + m.group(0))
if "--- TIMEOUT" in text: bad.append("%d commands did not come back" % text.count("--- TIMEOUT"))
if len(blocks) != len(plan) + 1: bad.append("%d commands answered of %d" % (len(blocks), len(plan) + 1))
first = {}; differ = 0; ends = {}
for (r, job, i, c), b in zip(plan, blocks):
    body = [l for l in b if not l.startswith("=== ")]
    if job == "END":
        ends.setdefault(r, {})[c] = "\n".join(body); continue
    if (job, i) not in first:
        first[(job, i)] = body
    elif first[(job, i)] != body:
        differ += 1
        if differ <= 5:
            k = next((j for j, (x, y) in enumerate(zip(first[(job, i)], body)) if x != y), 0)
            bad.append("round %d, %s: `%s` printed %r, in the first round %r" % (
                r + 1, job, c[:50], body[k] if k < len(body) else None, first[(job, i)][k] if k < len(first[(job, i)]) else None))
if differ > 5: bad.append("... %d commands in all printed something else than in the first round" % differ)


def num(rx, s):
    m = re.search(rx, s)
    return int(m.group(1)) if m else -1


marks = []
for r in range(rounds):
    e = ends.get(r, {})
    marks.append((num(r"heap=(\d+)/", e.get("arenas", "")), num(r"KernelHeapFree:\s+(\d+)", e.get("cat /proc/meminfo", "")),
                  num(r"MemFree:\s+(\d+)", e.get("cat /proc/meminfo", "")), re.sub(r"\s+", " ", (e.get("ps | grep hamsh", "").split("\n") + ["", ""])[1]).strip()))
low = min(mk[0] for mk in marks[1:]) if rounds > 1 else 0
for r in range(2, rounds):
    # what the heap is trimmed to depends a little on the last jobs of the round
    if marks[r][0] > low + low // 4: bad.append("the shell's heap at the prompt: %d after round %d, %d at its lowest" % (marks[r][0], r + 1, low))
    if marks[r][1] < marks[1][1] - 1: bad.append("the kernel's free heap: %d kB after round 2, %d kB after round %d" % (marks[1][1], marks[r][1], r + 1))
print("soak: %d rounds of %d jobs (%d commands), seed %d, %s" % (rounds, len(POOL), len(plan), seed, kind))
for r, mk in enumerate(marks):
    print("soak: after round %d: shell heap %d, kernel heap free %d kB, MemFree %d kB; ps: %s" % (r + 1, mk[0], mk[1], mk[2], mk[3]))
for b in bad: print("soak: PROBLEM: " + b)
print("soak: %d problems" % len(bad))
sys.exit(1 if bad else 0)
