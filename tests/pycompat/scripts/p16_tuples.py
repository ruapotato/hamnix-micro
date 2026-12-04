p = (3, 4)
x, y = p
print(p, x, y, len(p), p[1])
def minmax(xs):
    return min(xs), max(xs)
lo, hi = minmax([4, 9, 1])
print(lo, hi)
a, b = 1, 2
a, b = b, a
print(a, b)
pts = [(1, 2), (3, 1), (0, 5)]
pts.sort(key=lambda t: t[1])
print(pts)
print((1, 2) + (3,), (0,) * 3, tuple([1, 2]))
