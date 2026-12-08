# binascii: hexlify unhexlify b2a_base64 a2b_base64 crc32
_B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'

def hexlify(data, sep=None):
    h = bytes(data).hex()
    if sep is None:
        return h.encode()
    if isinstance(sep, (bytes, bytearray)):
        sep = bytes(sep).decode()
    return sep.join([h[i:i + 2] for i in range(0, len(h), 2)]).encode()

def unhexlify(s):
    if isinstance(s, (bytes, bytearray)):
        s = bytes(s).decode()
    if len(s) % 2:
        raise ValueError('odd-length string')
    return bytes([int(s[i:i + 2], 16) for i in range(0, len(s), 2)])

def b2a_base64(data, newline=True):
    data = bytes(data)
    out = []
    n = len(data)
    for i in range(0, n, 3):
        c = data[i:i + 3]
        v = c[0] << 16
        if len(c) > 1:
            v |= c[1] << 8
        if len(c) > 2:
            v |= c[2]
        out.append(_B64[v >> 18])
        out.append(_B64[(v >> 12) & 63])
        out.append(_B64[(v >> 6) & 63] if len(c) > 1 else '=')
        out.append(_B64[v & 63] if len(c) > 2 else '=')
    if newline:
        out.append('\n')
    return ''.join(out).encode()

def a2b_base64(s):
    if isinstance(s, (bytes, bytearray)):
        s = bytes(s).decode()
    out = bytearray()
    v = 0
    k = 0
    for c in s:
        if c == '=':
            break
        i = _B64.find(c)
        if i < 0:
            continue
        v = ((v << 6) | i) & 0xFFFF
        k += 6
        if k >= 8:
            k -= 8
            out.append((v >> k) & 255)
    return bytes(out)

def crc32(data, value=0):
    c = value ^ 0xFFFFFFFF
    for b in bytes(data):
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
    return c ^ 0xFFFFFFFF
