xs = [5, 3, 8, 1]
xs.append(7)
xs.insert(0, 9)
print(xs, len(xs))
xs.sort()
print(xs)
xs.reverse()
print(xs, xs.pop(), xs.pop(0), xs)
print(xs.index(5), xs.count(3), 8 in xs)
ys = xs + [100, 200]
print(ys[1:3], ys[-2:], sum(ys))
del ys[0]
print(ys)
zs = [i * i for i in range(6) if i % 2 == 0]
print(zs, sorted([3, 1, 2], reverse=True))
grid = [[0] * 3 for _ in range(2)]
grid[1][2] = 5
print(grid)
a, b, *rest = [1, 2, 3, 4, 5]
print(a, b, rest)
