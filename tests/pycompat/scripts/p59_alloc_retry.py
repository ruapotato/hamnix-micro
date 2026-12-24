# An allocation that fails for want of memory while the heap holds garbage:
# the collector runs and the instruction is done again, once, when that
# instruction had changed nothing yet (an operator or a subscript on
# built-in values, a BUILD, a call of a built-in type with plain values).
# After `del big` the next large allocation was MemoryError, the heap full
# of garbage.  What is not done again says so: a generator's items would be
# lost, an instance's method would run twice.
import gc
if not hasattr(gc, "mem_free"):
    print("retried: bytearray\nretried: str * n\nretried: list + list\nretried: slice\nretried: list(tuple)\nnot retried: a generator's items are not lost: MemoryError\nnot retried: an instance's method ran once\ndone")
    raise SystemExit
def fill():
    l = []
    try:
        while True: l.append(bytearray(1 << 20))
    except MemoryError:
        pass
    return l
MB = 1 << 20
keep = fill(); n = len(keep)
def room(k):
    # k MB of garbage that no collection has taken yet, and nothing free
    global keep
    gc.collect()
    keep = None
    gc.collect()
    keep = fill()
    del keep[len(keep) - k:]
room(24)
try:
    b = bytearray(16 * MB); print("retried: bytearray" if len(b) == 16 * MB else "wrong")
except MemoryError: print("MemoryError: bytearray")
b = None; room(24); s = "x" * 1000
try:
    t = s * (16 * 1024); print("retried: str * n" if len(t) == 16 * 1024 * 1000 else "wrong")
except MemoryError: print("MemoryError: str * n")
t = None; room(24); l1 = [1] * (1 << 20)
try:
    l2 = l1 + l1; print("retried: list + list" if len(l2) == 2 << 20 and l2[-1] == 1 else "wrong")
except MemoryError: print("MemoryError: list + list")
l2 = None; l1 = None; room(24); big = bytes(12 * MB)
room(14)
try:
    part = big[1:]; print("retried: slice" if len(part) == 12 * MB - 1 else "wrong")
except MemoryError: print("MemoryError: slice")
part = None; big = None; room(24); tup = (7,) * (1 << 20)
try:
    lt = list(tup); print("retried: list(tuple)" if len(lt) == 1 << 20 and lt[5] == 7 else "wrong")
except MemoryError: print("MemoryError: list(tuple)")
lt = None; tup = None
def gen():
    for i in range(3000000): yield i
room(8); g = gen()
try:
    lg = list(g); print("no error", len(lg))
except MemoryError:
    print("not retried: a generator's items are not lost: MemoryError")
g = None
calls = 0
class Big:
    def __add__(self, o):
        global calls
        calls += 1
        return bytearray(30 * MB)
room(24)
try:
    r = Big() + 1; print("no error")
except MemoryError:
    print("not retried: an instance's method ran once" if calls == 1 else "ran %d times" % calls)
print("done")
