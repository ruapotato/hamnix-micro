def check(v):
    assert v > 0, "must be positive"
    return v
print(check(3))
try:
    check(-1)
except AssertionError as e:
    print("assert:", e)
def risky(n):
    if n > 2:
        raise RuntimeError("too big: %d" % n)
    return n
for i in range(5):
    try:
        print(risky(i))
    except RuntimeError as e:
        print("error", e)
        break
