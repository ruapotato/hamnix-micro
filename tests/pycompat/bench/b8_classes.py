# objects: attribute access and method calls
class Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def move(self, dx, dy):
        self.x += dx
        self.y += dy

    def dist2(self):
        return self.x * self.x + self.y * self.y

pts = [Point(i, -i) for i in range(50)]
t = 0
for r in range(200):
    for p in pts:
        p.move(1, 2)
        t += p.dist2() % 7
print(t)
