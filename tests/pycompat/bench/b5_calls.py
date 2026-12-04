# function calls
def add(a, b):
    return a + b

def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

t = 0
for i in range(30000):
    t = add(t, i)
print(t, fib(20))
