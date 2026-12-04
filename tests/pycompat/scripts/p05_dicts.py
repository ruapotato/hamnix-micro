d = {"temp": 21.5, "hum": 40}
d["pressure"] = 1013
print(d["temp"], d.get("x"), d.get("x", 0), len(d))
for k in sorted(d):
    print(k, d[k])
print(sorted(d.keys()), sorted(d.values()))
print("hum" in d, "x" in d)
d.pop("hum")
print(sorted(d.items()))
counts = {}
for w in "the cat and the hat and the bat".split():
    counts[w] = counts.get(w, 0) + 1
print(sorted(counts.items()))
sq = {n: n * n for n in range(5)}
print(sq)
d2 = dict(a=1, b=2)
d2.update({"c": 3})
print(sorted(d2.items()))
