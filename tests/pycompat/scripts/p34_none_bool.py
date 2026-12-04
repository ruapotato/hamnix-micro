x = None
print(x is None, x is not None, x == None)
def f():
    pass
print(f())
print(bool(0), bool(""), bool([]), bool([0]), bool("0"), bool(None))
v = [] or "default"
print(v, 0 and 1, 3 and 4, None or 0)
print(not None, not 1)
if not []:
    print("empty")
