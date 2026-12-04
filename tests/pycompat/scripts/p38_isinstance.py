vals = [1, 2.5, "s", [1], (1,), {"a": 1}, None]
for v in vals:
    print(type(v).__name__, isinstance(v, int), isinstance(v, (list, tuple)))
print(str(5) == "5", int("5") == 5, type(3) is int)
