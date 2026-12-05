# The dispatch loop's fast paths (lib/py/vm.ad) give what the slow ones do.
# Small ints: floor division and modulo with every sign, shifts, the edges
# of the small range (2**30) where a result must become a big int.
for a in (7, -7, 0, 1073741823, -1073741824):
    for b in (2, -2, 3, -3, 1, -1):
        print(a, b, a // b, a % b, a * b, a + b, a - b)
print(1 << 29, 1 << 30, 1 << 31, -1 << 30, 3 << 40, 5 >> 1, -5 >> 1, -5 >> 40, 1073741823 + 1)
for i in range(1073741820, 1073741826):
    print(i)
for i in range(-3, 3, 2):
    print(i)
try:
    print(1 % 0)
except ZeroDivisionError:
    print("ZeroDivisionError")
try:
    print(1 // 0)
except ZeroDivisionError:
    print("ZeroDivisionError")

# Global names: the hint of a LOAD_GLOBAL stays right when the name moves
# from builtins to the globals and back, and when the globals change.
def f():
    return len("abc")
print(f())
len = lambda s: 99
print(f())
del len
print(f())
counter = 0
def bump():
    global counter
    counter += 1
for _ in range(3):
    bump()
print(counter)
def g():
    return later
try:
    g()
except NameError:
    print("NameError")
later = "defined"
print(g())
glist = []
for i in range(5):
    glist.append(i)
    if i == 2:
        newname = i
print(glist, newname)

# Attributes: an instance's own value, a method, a method shadowed by an
# instance attribute after the call site has a hint, a property added to
# the class later, __setattr__.
class P:
    def __init__(self, x):
        self.x = x
    def get(self):
        return self.x
ps = [P(i) for i in range(4)]
t = 0
for p in ps:
    t += p.get() + p.x
    p.x = p.x * 10
print(t, [p.x for p in ps])
ps[2].get = lambda: "own"
print([p.get() for p in ps])
class Q:
    def __init__(self):
        self.v = 1
def readv(o):
    return o.v
q = Q()
print(readv(q), readv(q))
Q.v = property(lambda self: "prop")
print(readv(q))
class S:
    def __setattr__(self, k, v):
        object.__setattr__(self, k, v * 2)
s = S()
for i in range(3):
    s.a = i
print(s.a)

# Sorting small ints in place, with reverse and with other values mixed in.
xs = [(i * 7919) % 101 for i in range(30)]
xs.sort()
print(xs)
xs.sort(reverse=True)
print(xs[:5])
ys = [3, 1.5, 2, -1]
ys.sort()
print(ys)
print(sorted([5, -2, 9, 0, -1073741824, 1073741823]))

# Items: lists and tuples by small ints, negative ones, out of range; list
# item stores; appends that fill a list's room and go past it.
L = [10, 20, 30]
T = (1, 2, 3)
print(L[0], L[-1], L[-3], T[1], T[-2])
for bad in (3, -4, 1073741823):
    try:
        print(L[bad])
    except IndexError:
        print("IndexError", bad)
L[1] = 99
L[-1] = 77
print(L)
try:
    L[5] = 1
except IndexError:
    print("IndexError store")
try:
    T[0] = 5
except TypeError:
    print("TypeError tuple store")
acc = []
for i in range(40):
    acc.append(i * i)
print(len(acc), acc[-1], sum(acc))
sq = [x for x in range(50) if x % 7 == 0]
print(sq)
class Bag:
    def __init__(self):
        self.items = []
    def append(self, x):
        self.items.append(-x)
b = Bag()
for i in range(3):
    b.append(i)
print(b.items)
d = {"a": 1}
print(d["a"], "abc"[1], "abc"[-1])
