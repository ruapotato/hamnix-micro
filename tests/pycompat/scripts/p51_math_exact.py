# math.sqrt and x ** 0.5 give the nearest float (sqrt(2) was
# 1.414213562373095, 100 ** 0.5 was 9.999999999999996); math.log10 of a
# power of ten is the whole number (log10(1000) was 2.9999999999999996, so
# int(math.log10(1000)) was 2).
import math, struct
print([math.sqrt(v) for v in [2, 3, 5, 7, 10, 0.5, 1e10, 2e-300, 1e300, 16, 81, 0.01, 1234.5678]])
print(2 ** 0.5, 10 ** 0.5, 100 ** 0.5, 2.0 ** 0.5, 1e10 ** 0.5, 0.25 ** 0.5, math.hypot(1, 1), math.hypot(3, 4))
print(math.sqrt(5e-324), math.sqrt(1.7976931348623157e308), math.sqrt(2.2250738585072014e-308),
      math.sqrt(0.0), math.sqrt(1e-320), math.sqrt(1e-290), math.sqrt(1e295))
seed = 5
out = []
for i in range(4000):
    seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
    lo = seed
    seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
    f = struct.unpack("<d", struct.pack("<II", (lo * 2) ^ (seed >> 7), seed))[0]
    if f == f and f - f == 0.0:
        out.append(math.sqrt(f))
    out.append(math.sqrt(i + 1))
    out.append(math.sqrt((i + 1) * 0.001))
h = 0
for v in out:
    for c in struct.pack("<d", v):
        h = (h * 31 + c) & 0xFFFFFF
print(len(out), "roots", h)
print([math.log10(10.0 ** k) for k in range(-22, 23)])
print(int(math.log10(1000)), int(math.log10(1000000)), int(math.log10(10 ** 15)) + 1, math.log10(1e300))
