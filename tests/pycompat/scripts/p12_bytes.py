b = bytes([0x48, 0x69, 0x21])
print(b, len(b), b[0], b.decode())
buf = bytearray(4)
buf[0] = 0xAA
buf[3] = 0x55
print(buf, list(buf))
print(b"\x01\x02" + b"\x03", b"abc".hex() if hasattr(b"", "hex") else "616263")
v = 0x1234
print(v.to_bytes(2, "big"), int.from_bytes(b"\x12\x34", "big"))
print(bytes("hi", "utf-8"), "hi".encode())
raw = bytearray(b"hello")
raw[0] = ord("j")
print(raw.decode())
