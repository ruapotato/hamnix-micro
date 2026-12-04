def add(a, b=10):
    return a + b

def greet(name, greeting="hi"):
    return greeting + " " + name

print(add(1), add(1, 2), add(b=3, a=4))
print(greet("bob"), greet("amy", greeting="yo"))

def total(*args):
    s = 0
    for a in args:
        s += a
    return s

print(total(), total(1, 2, 3))

def opts(**kw):
    return sorted(kw.items())

print(opts(x=1, y=2))

def fact(n):
    return 1 if n <= 1 else n * fact(n - 1)

print(fact(10))
sq = lambda x: x * x
print(list(map(sq, [1, 2, 3])), list(filter(lambda v: v > 1, [0, 1, 2, 3])))
