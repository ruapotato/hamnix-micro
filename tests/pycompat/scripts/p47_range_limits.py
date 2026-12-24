# Ranges near the ends of 64 bits: the count, the items, the iteration and
# the slices must not wrap (stop - start and the item after the last one
# can be outside an int64).
MAX = 9223372036854775807
MIN = -MAX - 1
r = range(5, MAX, 7)
print(len(r), r[0], r[-1], r[len(r) // 2])
r = range(MAX, MIN, -3)
print(len(r), r[0], r[-1], MAX - 3 in r, MAX - 4 in r, r.index(MAX - 6))
r = range(MIN, MAX, MAX)
print(len(r), list(r), 0 in r, -1 in r, MAX - 1 in r, r.index(MAX - 1), r.count(-1))
print(list(range(MAX - 7, MAX, 5)), list(range(MIN + 7, MIN, -5)))
print(range(0, MAX, 4611686018427387904)[1], list(range(1, 10, MAX)))
n = 0
for v in range(MAX - 3, MAX):
    n += 1
print(n, v == MAX - 1)
r = range(MIN, MAX, 3)[::2305843009213693952]
print(len(r), list(r))
r = range(MIN + 3, MAX, 3)[::-1]
print(len(r), r[0], r[-1] == MIN + 3, list(r[-2:]), list(r[:2]))
r = range(MAX - 1, MIN, -3)[::-1]
print(len(r), r[0], r[-1] == MAX - 1, list(r[-2:]), list(r[:2]))
print(list(range(10)[::4611686018427387904]), list(range(10)[::-4611686018427387904]), list(range(10)[5:5]))
# a slice's count with a step near the ends of 64 bits
print([1,2,3][::MAX], [1,2,3][::MIN], "abc"[::MAX], "abc"[::MIN], (1,2,3)[1::MAX-1], b"abc"[::MIN], list(range(10))[MAX:MIN:-1], "h\u00e9llo"[::MIN], bytearray(b"xyz")[::MAX])
a = [1,2,3]; a[::MAX] = [9]; print(a); del a[::MIN]; print(a)
try:
    print(len(range(MIN, MAX)))
except OverflowError:
    print("OverflowError")
print("done")
