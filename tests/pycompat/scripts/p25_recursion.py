def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)
print([fib(i) for i in range(15)])
def depth(n):
    if n == 0:
        return 0
    return 1 + depth(n - 1)
print(depth(20))
def hanoi(n, a, b, c, moves):
    if n == 0:
        return
    hanoi(n - 1, a, c, b, moves)
    moves.append((a, c))
    hanoi(n - 1, b, a, c, moves)
m = []
hanoi(5, "A", "B", "C", m)
print(len(m), m[:3])
