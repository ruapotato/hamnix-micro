# building strings
s = ""
n = 0
for i in range(20000):
    s = s + str(i % 10)
    if len(s) > 100:
        n += len(s)
        s = ""
print(n, s)
