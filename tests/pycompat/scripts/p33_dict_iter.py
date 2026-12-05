d = {"b": 2, "a": 1, "c": 3}
print(sorted(d))
for k, v in sorted(d.items()):
    print(k, v)
print(sorted(d.keys()), sorted(d.values()))
d2 = {k: v for k, v in d.items() if v > 1}
print(sorted(d2.items()))
del d["b"]
print(sorted(d.items()), len(d))
print(d.setdefault("z", 26), sorted(d.items()))
