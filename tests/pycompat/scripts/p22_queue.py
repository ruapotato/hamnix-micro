class Queue:
    def __init__(self, size):
        self.buf = [None] * size
        self.head = 0
        self.tail = 0
        self.n = 0
    def put(self, v):
        if self.n == len(self.buf):
            raise OverflowError("full")
        self.buf[self.tail] = v
        self.tail = (self.tail + 1) % len(self.buf)
        self.n += 1
    def get(self):
        if self.n == 0:
            return None
        v = self.buf[self.head]
        self.head = (self.head + 1) % len(self.buf)
        self.n -= 1
        return v
    def __len__(self):
        return self.n
q = Queue(3)
for i in range(3):
    q.put(i * 10)
try:
    q.put(99)
except OverflowError as e:
    print("overflow:", e)
print(q.get(), q.get(), len(q))
q.put(5)
print(q.get(), q.get(), q.get())
