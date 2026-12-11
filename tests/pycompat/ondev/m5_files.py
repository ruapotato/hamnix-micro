# file objects nobody holds give their descriptors back (lib/py/io.ad,
# py_fd_reclaim); OSError carries the system's errno; /proc/self/fd
import os, errno, gc
F = "/tmp/m5.tmp"
f = open(F, "w")
f.write("hello\n")
f.close()
def nfd():
    f = open("/proc/self/fd")
    n = len(f.readlines())
    f.close()
    return n
base = nfd()
n = 0
top = 0
for i in range(3000):
    n += len(open(F).read())
    if i % 50 == 0:
        top = max(top, nfd())
r = [n, top - base <= 5]
def err(path, mode="r"):
    try:
        open(path, mode)
    except OSError as e:
        return errno.errorcode.get(e.errno, e.errno)
    return "opened"
r.append(err("/nonexistent/x"))
r.append(err("/nonexistent/x", "w"))
r.append(err("/tmp", "w"))
r.append(err("/proc/version", "w"))
keep = []
try:
    for i in range(40):
        keep.append(open(F))
except OSError as e:
    r.append(str(e))
r.append(len(keep) > 5)
# a command and a capture while the descriptors are held by garbage
keep = None
c = $(cat /tmp/m5.tmp | wc -l)
r.append(int(c))
keep = [open(F) for i in range(8)]
gc.collect()
keep = None
c = $(cat /tmp/m5.tmp | wc -l)
r.append(int(c))
r.append(len(os.listdir("/tmp")) > 0)
# a generator left in the middle of a file, a with block left by an exception
def lines():
    for l in open(F):
        yield l
for i in range(200):
    g = lines()
    next(g)
    try:
        with open(F) as h:
            raise ValueError("x")
    except ValueError:
        pass
g = None
try:
    os.remove("/tmp/m5.none")
except OSError as e:
    r.append(e.errno)
os.remove(F)
gc.collect()
r.append(nfd() - base)
# a directory is read as a file, as in Plan 9: its names, a line each
d = open("/dev")
names = d.read().split("\n")
d.close()
r.append(names[:-1] == os.listdir("/dev") and "null" in names and names[-1] == "")
print(r)
