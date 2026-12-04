out = ""
for i in range(10):
    out += str(i)
print(out)
parts = []
for i in range(5):
    parts.append("item%d" % i)
print(",".join(parts))
s = "".join([chr(ord("a") + i) for i in range(26)])
print(s, s[2:5])
print("-" * 20)
