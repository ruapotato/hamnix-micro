class Sensor:
    count = 0

    def __init__(self, name):
        self.name = name
        Sensor.count += 1

    def read(self):
        return 0

    def describe(self):
        return "%s: %s" % (self.name, self.read())


class Thermo(Sensor):
    def __init__(self, name, t):
        super().__init__(name)
        self.t = t

    def read(self):
        return self.t


s = [Sensor("base"), Thermo("room", 21)]
for x in s:
    print(x.describe())
print(Sensor.count, isinstance(s[1], Sensor), isinstance(s[0], Thermo))
print(type(s[1]).__name__)
