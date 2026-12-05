# lists: append, index, sort, comprehension
xs = []
for i in range(3000):
    xs.append((i * 7919) % 3000)
xs.sort()
ys = [x * 2 for x in xs if x % 3 == 0]
t = 0
for i in range(len(ys)):
    t += ys[i]
print(len(ys), t, xs[0], xs[-1])
