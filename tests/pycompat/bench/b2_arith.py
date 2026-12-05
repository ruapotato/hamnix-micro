# integer arithmetic in a for loop
t = 0
for i in range(100000):
    t = (t + i * 3 - (i >> 1)) % 1000003
print(t)
