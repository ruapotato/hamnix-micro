xs = list(range(10))
print(xs[2:5], xs[:3], xs[7:], xs[::3], xs[-3:], xs[::-2])
xs[1:3] = [100, 200, 300]
print(xs)
s = "abcdefgh"
print(s[1:-1], s[-4:-1], s[-3:])
b = bytes(range(8))
print(list(b[2:5]))
