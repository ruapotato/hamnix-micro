# One object of 32 MB or more: MemoryError here (an object's header cannot
# count it), never a heap that can no longer be walked.  On the PC build,
# whose heap is 256 MB, "a" * (1 << 25) left a broken heap behind
# (UnboundLocalError: local variable '.0' at the next comprehension).
import gc
keep = ["k%d" % i for i in range(1000)]
try:
    s = "a" * (1 << 25)
    t = ["x%d" % i for i in range(1000)]
    gc.collect()
    ok = len(s) == 1 << 25 and s[-1] == "a" and t[999] == "x999" and keep[999] == "k999"
except MemoryError:
    ok = True
print("an object of 32 MB:", ok)
try:
    b = bytearray(1 << 26)
    l = [0] * (1 << 24)
    gc.collect()
    ok = len(b) == 1 << 26 and len(l) == 1 << 24 and keep[0] == "k0"
except MemoryError:
    ok = True
print("larger ones:", ok)
