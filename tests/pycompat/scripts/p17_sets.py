s = {1, 2, 3}
s.add(4)
s.discard(1)
print(sorted(s), 2 in s, len(s))
t = {3, 4, 5}
print(sorted(s | t), sorted(s & t), sorted(s - t))
print(sorted(set("hello")))
