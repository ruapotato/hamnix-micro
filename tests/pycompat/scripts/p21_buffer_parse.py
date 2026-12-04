# parse a sensor frame: header, length, payload, checksum
frame = bytes([0xAA, 0x04, 0x10, 0x20, 0x30, 0x40, 0xA0])
def checksum(data):
    c = 0
    for x in data:
        c = (c + x) & 0xFF
    return c
if frame[0] == 0xAA:
    n = frame[1]
    payload = frame[2:2 + n]
    ok = checksum(payload) == frame[2 + n]
    print("len", n, "payload", list(payload), "ok", ok)
words = [(payload[i] << 8) | payload[i + 1] for i in range(0, n, 2)]
print([hex(w) for w in words])
