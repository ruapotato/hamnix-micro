names = ["a", "b", "c"]
vals = [1, 2, 3]
for i, n in enumerate(names):
    print(i, n)
for n, v in zip(names, vals):
    print(n, v)
print(list(enumerate(names, 1)))
print(sorted(dict(zip(names, vals)).items()))
print(list(reversed(vals)), any([0, 1]), all([1, 0]))
print(list(range(10, 0, -3)))
