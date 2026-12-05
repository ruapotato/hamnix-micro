class LED:
    def __init__(self, pin):
        self.pin = pin
        self.state = False

    def on(self):
        self.state = True

    def off(self):
        self.state = False

    def toggle(self):
        self.state = not self.state

    def __repr__(self):
        return "LED(%d, %s)" % (self.pin, "on" if self.state else "off")

led = LED(13)
led.on()
print(led)
led.toggle()
print(led, led.pin)
leds = [LED(i) for i in range(3)]
for l in leds:
    l.toggle()
print(leds)
