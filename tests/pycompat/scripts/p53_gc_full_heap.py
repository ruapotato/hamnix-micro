# Garbage is collected in time when more than half of all the memory there
# is holds live data, and a MemoryError's handler has memory to work with.
# (The next collection was due at twice the live size, however much the
# heap could really have: beyond half, never.)
import gc
if not hasattr(gc, "mem_free"):
    # CPython on a PC would take all its memory: the answers, and no more
    print("full after some MB\ngarbage collected in time: True\ncaught: 0, 1, 2, 3, 4 True")
    raise SystemExit
keep = []
try:
    while True:
        keep.append(bytearray(1 << 20))
except MemoryError:
    # the handler runs with the garbage of the failed frames given back
    msg = "full after %s" % ("some" if len(keep) > 8 else "few")
    print(msg, "MB")
n = len(keep)
del keep[n * 2 // 3:]                 # a third is free; two thirds stay live
gc.collect()
turns = 0
try:
    for i in range(4 * n):
        s = bytearray(1 << 18)        # garbage, 4 times all the memory in total
        turns += 1
    print("garbage collected in time:", turns == 4 * n)
except MemoryError:
    print("MemoryError with the heap full of garbage, at turn", turns, "of", 4 * n)
def fill():
    l = []
    while True:
        l.append("x" * 100000)
try:
    fill()
except MemoryError:
    print("caught:", ", ".join(str(i) for i in range(5)), len(keep) == n * 2 // 3)
