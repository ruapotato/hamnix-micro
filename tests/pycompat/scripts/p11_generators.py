def countdown(n):
    while n > 0:
        yield n
        n -= 1

print(list(countdown(5)))

def fib():
    a, b = 0, 1
    while True:
        yield a
        a, b = b, a + b

out = []
for v in fib():
    if v > 50:
        break
    out.append(v)
print(out)
print(sum(x * x for x in range(10)))
g = countdown(3)
print(next(g), next(g), next(g))
