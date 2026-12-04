def make_counter():
    count = 0
    def inc():
        nonlocal count
        count += 1
        return count
    return inc

c = make_counter()
c()
c()
print(c())

def adder(n):
    return lambda x: x + n

add5 = adder(5)
print(add5(10))

total = 0
def bump(v):
    global total
    total += v

bump(3)
bump(4)
print(total)
