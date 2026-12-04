REG_CTRL = 0x20
reg = 0
reg |= 1 << 3
reg |= 1 << 0
print(bin(reg), hex(reg), reg & 0x08 != 0)
reg &= ~(1 << 3)
print(bin(reg))
raw = (0x12 << 8) | 0x34
print(hex(raw), raw >> 8, raw & 0xFF)
def twos(v, bits):
    if v & (1 << (bits - 1)):
        v -= 1 << bits
    return v
print(twos(0xFFF0, 16), twos(0x0010, 16))
print("{:08b}".format(0x5A), "%04x" % 0xBEEF)
