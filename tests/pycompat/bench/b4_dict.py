# dictionary inserts and lookups
d = {}
for i in range(1000):
    d["k" + str(i)] = i
t = 0
for r in range(30):
    for i in range(1000):
        t += d["k" + str(i)]
print(len(d), t)
