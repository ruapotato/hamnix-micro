class Vec:
    def __init__(self, x, y):
        self.x = x
        self.y = y
    def __add__(self, o):
        return Vec(self.x + o.x, self.y + o.y)
    def __eq__(self, o):
        return self.x == o.x and self.y == o.y
    def __str__(self):
        return "(%d, %d)" % (self.x, self.y)
    @property
    def mag2(self):
        return self.x * self.x + self.y * self.y
    @staticmethod
    def zero():
        return Vec(0, 0)
a = Vec(1, 2)
b = Vec(3, 4)
print(a + b, (a + b).mag2, a == Vec(1, 2), Vec.zero())
