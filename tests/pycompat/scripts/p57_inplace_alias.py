# `l *= n`, `buf += data` and `buf *= n` change the object itself, as
# `l += x` does: another name of it sees the change (they made a new
# object: a function that did `buf += data` left the caller's bytearray).
a = [1, 2]; b = a; a *= 2; print(a, b, a is b)
a = [1, 2]; b = a; a += [3]; print(a, b, a is b)
a = [1, 2]; b = a; a *= 0; print(a, b, a is b)
a = bytearray(b"ab"); b = a; a *= 2; print(a, b, a is b)
a = bytearray(b"ab"); b = a; a += b"c"; print(a, b, a is b)
a = {1}; b = a; a |= {2}; print(sorted(a), sorted(b), a is b)
a = {1, 2}; b = a; a &= {2}; print(sorted(a), sorted(b), a is b)
a = {1, 2}; b = a; a -= {2}; a ^= {5}; print(sorted(a), sorted(b), a is b)
a = {1: 2}; b = a; a |= {3: 4}; print(a, b, a is b)
a = (1,); b = a; a += (2,); print(a, b)
a = "x"; b = a; a *= 2; print(a, b)
def add(buf, data):
    buf += data
out = bytearray(b"12"); add(out, b"34"); add(out, bytearray(b"5")); print(out)
l = [0]; m = l; l *= 3; m.append(7); print(l)
