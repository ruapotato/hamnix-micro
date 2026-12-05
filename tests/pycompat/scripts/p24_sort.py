people = [("ann", 31), ("bob", 25), ("cid", 35), ("dee", 25)]
print(sorted(people, key=lambda p: p[1]))
print(sorted(people, key=lambda p: (-p[1], p[0])))
words = "delta alpha charlie bravo".split()
words.sort()
print(words)
words.sort(key=lambda w: (len(w), w))
print(words)
print(max(people, key=lambda p: p[1]), min(words, key=len))
