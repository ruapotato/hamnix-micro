# a descriptor belongs to the process that opened it: a file opened in a
# `ns { }` block (a child that borrows the shell's heap) and left open is
# closed for the shell, and the shell's collection closes no descriptor of
# its own for it; a file of the shell closed in a block stays the shell's
import gc
F = "/tmp/m7.tmp"
w = open(F, "w")
w.write("one\ntwo\n")
w.close()
def nfd():
    f = open("/proc/self/fd")
    n = len(f.readlines())
    f.close()
    return n
base = nfd()
g = open(F)
ns { f = open(F) ; n1 = f.fileno() ; x = f.readline() }
k = open(F)
r = [x, k.fileno() == n1]
try:
    f.read()
except ValueError as e:
    r.append(str(e))
f.close()
f = None
gc.collect()
r.append(k.readline())
ns { g.close() ; k.close() }
r.append([g.readline(), k.readline()])
g.close()
k.close()
gc.collect()
r.append(nfd() - base)
import os
os.remove(F)
print(r)
