# machine: MicroPython's hardware API over Hamnix Micro's device files
import time as _time

def _wr(path, text):
    with open(path, 'w') as f:
        f.write(text)

def _rd(path):
    with open(path) as f:
        return f.read()

class Pin:
    IN = 0
    OUT = 1
    OPEN_DRAIN = 2
    PULL_UP = 1
    PULL_DOWN = 2
    IRQ_RISING = 1
    IRQ_FALLING = 2
    def __init__(self, id, mode=-1, pull=-1, value=None):
        self.id = id
        self._path = '/dev/gpio/%s' % (id,)
        self.init(mode, pull, value)
    def init(self, mode=-1, pull=-1, value=None):
        if mode == Pin.OUT or mode == Pin.OPEN_DRAIN:
            _wr(self._path, 'out')
        elif mode == Pin.IN:
            _wr(self._path, 'in')
        if pull == Pin.PULL_UP:
            _wr('/dev/gpioev/%s' % (self.id,), 'pullup')
        elif pull == Pin.PULL_DOWN:
            _wr('/dev/gpioev/%s' % (self.id,), 'pulldown')
        if value is not None:
            self.value(value)
    def value(self, v=None):
        if v is None:
            t = _rd(self._path).strip()
            return 1 if t == '1' else 0
        _wr(self._path, '1' if v else '0')
    def __call__(self, v=None):
        return self.value(v)
    def on(self):
        self.value(1)
    def off(self):
        self.value(0)
    def high(self):
        self.value(1)
    def low(self):
        self.value(0)
    def toggle(self):
        self.value(1 - self.value())
    def __repr__(self):
        return 'Pin(%s)' % (self.id,)

class Signal:
    def __init__(self, pin, invert=False):
        self._pin = pin
        self._inv = invert
    def value(self, v=None):
        if v is None:
            return self._pin.value() ^ (1 if self._inv else 0)
        self._pin.value((1 if v else 0) ^ (1 if self._inv else 0))
    def on(self):
        self.value(1)
    def off(self):
        self.value(0)

class I2C:
    def __init__(self, id=0, scl=None, sda=None, freq=400000):
        self.id = id
        self._ctl = '/dev/i2c/%d/ctl' % (id,)
        self._data = '/dev/i2c/%d/data' % (id,)
    def scan(self):
        found = []
        for a in range(0x08, 0x78):
            _wr(self._ctl, 'w %x' % (a,))
            if _rd(self._ctl).split()[-1] != 'ok':
                _wr(self._ctl, 'r %x 1' % (a,))
                if _rd(self._ctl).split()[-1] == 'nack':
                    continue
            found.append(a)
        return found
    def readfrom(self, addr, nbytes, stop=True):
        _wr(self._ctl, 'addr %x' % (addr,))
        _wr(self._ctl, 'count %d' % (nbytes,))
        with open(self._data, 'rb') as f:
            return f.read(nbytes)
    def readfrom_into(self, addr, buf, stop=True):
        d = self.readfrom(addr, len(buf))
        for i in range(len(d)):
            buf[i] = d[i]
    def writeto(self, addr, buf, stop=True):
        _wr(self._ctl, 'addr %x' % (addr,))
        with open(self._data, 'wb') as f:
            f.write(bytes(buf))
        return len(buf)
    def readfrom_mem(self, addr, memaddr, nbytes, addrsize=8):
        self.writeto(addr, bytes([memaddr & 0xFF]))
        return self.readfrom(addr, nbytes)
    def readfrom_mem_into(self, addr, memaddr, buf, addrsize=8):
        d = self.readfrom_mem(addr, memaddr, len(buf))
        for i in range(len(d)):
            buf[i] = d[i]
    def writeto_mem(self, addr, memaddr, buf, addrsize=8):
        self.writeto(addr, bytes([memaddr & 0xFF]) + bytes(buf))

SoftI2C = I2C

class SPI:
    MSB = 0
    LSB = 1
    def __init__(self, id=0, baudrate=1000000, polarity=0, phase=0, bits=8, firstbit=0, sck=None, mosi=None, miso=None):
        self.id = id
        self._ctl = '/dev/spi/%d/ctl' % (id,)
        self._data = '/dev/spi/%d/data' % (id,)
        self.init(baudrate, polarity, phase, firstbit=firstbit)
    def init(self, baudrate=1000000, polarity=0, phase=0, bits=8, firstbit=0, **kw):
        _wr(self._ctl, 'freq %d' % (baudrate,))
        _wr(self._ctl, 'mode %d' % (polarity * 2 + phase,))
        _wr(self._ctl, 'order ' + ('lsb' if firstbit == SPI.LSB else 'msb'))
    def write(self, buf):
        with open(self._data, 'wb') as f:
            f.write(bytes(buf))
    def read(self, nbytes, write=0):
        self.write(bytes([write]) * nbytes)
        with open(self._data, 'rb') as f:
            return f.read(nbytes)
    def readinto(self, buf, write=0):
        d = self.read(len(buf), write)
        for i in range(len(d)):
            buf[i] = d[i]
    def write_readinto(self, wbuf, rbuf):
        self.write(wbuf)
        with open(self._data, 'rb') as f:
            d = f.read(len(rbuf))
        for i in range(len(d)):
            rbuf[i] = d[i]
    def deinit(self):
        _wr(self._ctl, 'off')

class UART:
    def __init__(self, id=1, baudrate=9600, tx=None, rx=None, **kw):
        self.id = id
        self._ctl = '/dev/uart/%d/ctl' % (id,)
        self._data = '/dev/uart/%d/data' % (id,)
        self.init(baudrate, tx=tx, rx=rx)
    def init(self, baudrate=9600, tx=None, rx=None, **kw):
        _wr(self._ctl, 'baud %d' % (baudrate,))
        if tx is not None and rx is not None:
            _wr(self._ctl, 'pins %s %s' % (tx, rx))
        _wr(self._ctl, 'on')
    def write(self, buf):
        if isinstance(buf, str):
            buf = buf.encode()
        with open(self._data, 'wb') as f:
            f.write(buf)
        return len(buf)
    def read(self, nbytes=None):
        with open(self._data, 'rb') as f:
            return f.read(nbytes if nbytes is not None else 256)
    def readline(self):
        out = b''
        while not out.endswith(b'\n'):
            c = self.read(1)
            if not c:
                break
            out = out + c
        return out
    def deinit(self):
        _wr(self._ctl, 'off')

class PWM:
    def __init__(self, pin, freq=1000, duty_u16=None, duty_ns=None):
        self._pin = pin.id if isinstance(pin, Pin) else pin
        self._path = '/dev/pwm/0'
        self.freq(freq)
        _wr(self._path, 'pin 0 %s' % (self._pin,))
        if duty_u16 is not None:
            self.duty_u16(duty_u16)
        if duty_ns is not None:
            self.duty_ns(duty_ns)
    def freq(self, f=None):
        if f is None:
            return self._freq
        self._freq = f
        _wr(self._path, 'period %d' % (1000000 // f,))
    def duty_u16(self, d):
        _wr(self._path, 'duty 0 %d' % (d * 1000 // 65535,))
    def duty_ns(self, ns):
        _wr(self._path, 'us 0 %d' % (ns // 1000,))
    def deinit(self):
        _wr(self._path, 'off')

class ADC:
    def __init__(self, pin):
        self._pin = pin.id if isinstance(pin, Pin) else pin
        self._path = '/dev/adc/%s' % (self._pin,)
    def read_uv(self):
        return int(_rd(self._path).strip()) * 1000
    def read_u16(self):
        mv = int(_rd(self._path).strip())
        return min(65535, mv * 65535 // 3300)

def freq():
    return 600000000

def unique_id():
    return b'hamnix'

def idle():
    _time.sleep_ms(1)

def lightsleep(ms=None):
    _time.sleep_ms(ms if ms is not None else 1000)

def deepsleep(ms=None):
    lightsleep(ms)

def reset():
    import os
    os.system('halt')

def disable_irq():
    return 0

def enable_irq(state=0):
    pass
