# file objects nobody holds give their descriptors back; OSError's errno
import os
F = "p46_fdleak.tmp"
f = open(F, "w")
f.write("hello\n")
f.close()
n = 0
for i in range(2000):
    n += len(open(F).read())
print(n)
try:
    open("/nonexistent/x")
except OSError as e:
    print(e.errno, e)
keep = []
try:
    for i in range(40):
        keep.append(open(F))
    print("no limit")
except OSError as e:
    print(e.errno, e, len(keep) > 5)
keep = None
print(len(open(F).read()))
def lines():
    for l in open(F):
        yield l
for i in range(100):
    g = lines()
    next(g)
    try:
        with open(F) as h:
            raise ValueError("x")
    except ValueError:
        pass
print("left open: none")
os.remove(F)
try:
    os.remove(F)
except OSError as e:
    print(e.errno, e)
