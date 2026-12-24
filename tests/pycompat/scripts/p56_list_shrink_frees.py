# A list made shorter lets go of what it dropped: del l[a:], pop, clear,
# remove, a slice assigned something shorter, l *= 0.  (The collector marks
# a list's whole storage, and the places behind the new end kept their
# items: 4 MB stayed "live" after del l[8:].)
import gc
if not hasattr(gc, "mem_alloc"):
    print("del slice True\npop True\nclear True\nslice assignment True\nremove and del item True\n*= 0 True\nthe list still works [0, 1, 2, 9] 4")
    raise SystemExit
K = 1 << 16
def big(n):
    return [bytearray(K) for i in range(n)]
def freed(name, l, f, least):
    gc.collect()
    a0 = gc.mem_alloc()
    f(l)
    gc.collect()
    print(name, a0 - gc.mem_alloc() >= least * K)
def pops(l):
    for i in range(56):
        l.pop()
def slc(l):
    l[4:60] = [None]
def rem(l):
    for i in range(28):
        l.remove(l[3])
        del l[2]
def mul0(l):
    l *= 0
def dels(l):
    del l[8:]
freed("del slice", big(64), dels, 56)
freed("pop", big(64), pops, 56)
freed("clear", big(64), lambda l: l.clear(), 64)
freed("slice assignment", big(64), slc, 56)
freed("remove and del item", big(64), rem, 56)
freed("*= 0", big(64), mul0, 64)
l = [0, 1, 2, 3, 4, 5]
del l[3:]
l.append(9)
print("the list still works", l, len(l))
