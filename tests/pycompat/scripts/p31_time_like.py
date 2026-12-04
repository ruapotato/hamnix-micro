# a fake clock driving a scheduler, as on a board without real time
class Clock:
    def __init__(self):
        self.ms = 0
    def ticks_ms(self):
        return self.ms
    def sleep_ms(self, n):
        self.ms += n
clk = Clock()
tasks = [("blink", 250), ("read", 1000)]
last = {name: 0 for name, _ in tasks}
log = []
for step in range(12):
    clk.sleep_ms(125)
    now = clk.ticks_ms()
    for name, period in tasks:
        if now - last[name] >= period:
            last[name] = now
            log.append("%s@%d" % (name, now))
print(log)
