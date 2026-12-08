# random: MicroPython's random (xorshift32), seeded from the system's generator
_s = [0x2545F491]

def seed(n=None):
    if n is None:
        import os, time
        try:
            n = int.from_bytes(os.urandom(4), 'little')
        except Exception:
            n = 0
        n ^= time.ticks_us()
    n &= 0xFFFFFFFF
    _s[0] = n if n else 0x2545F491

def getrandbits(k):
    if k <= 0:
        return 0
    v = 0
    got = 0
    while got < k:
        x = _s[0]
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        _s[0] = x
        v = (v << 32) | x
        got += 32
    return v >> (got - k)

def randrange(start, stop=None, step=1):
    if stop is None:
        stop = start
        start = 0
    n = (stop - start + step - (1 if step > 0 else -1)) // step
    if n <= 0:
        raise ValueError('empty range for randrange()')
    lim = (1 << 32) - ((1 << 32) % n)
    while True:
        r = getrandbits(32)
        if r < lim:
            return start + (r % n) * step

def randint(a, b):
    return randrange(a, b + 1)

def random():
    return getrandbits(32) / 4294967296.0

def uniform(a, b):
    return a + (b - a) * random()

def choice(seq):
    if not seq:
        raise IndexError('cannot choose from an empty sequence')
    return seq[randrange(len(seq))]

def shuffle(x):
    for i in range(len(x) - 1, 0, -1):
        j = randrange(i + 1)
        x[i], x[j] = x[j], x[i]

seed()
