# binascii, collections, io, errno, random: what scripts do with them
# (CPython's output is the reference; random's values are not compared)
import binascii, collections, io, errno, random

print(binascii.hexlify(b"\x01\xab\xff"), binascii.unhexlify("01abFF"), binascii.unhexlify(b"00ff"), binascii.hexlify(b"\x01\x02", "-"))
for d in (b"", b"a", b"ab", b"abc", b"hello world!", bytes(range(256))[250:]):
    e = binascii.b2a_base64(d)
    print(e, binascii.a2b_base64(e) == d)
print(binascii.b2a_base64(b"xy", newline=False), binascii.a2b_base64("aGFtbml4"), binascii.crc32(b"hello"), binascii.crc32(b" world", binascii.crc32(b"hello")), binascii.crc32(b""))
try:
    binascii.unhexlify("abc")
except ValueError:
    print("ValueError")

P = collections.namedtuple("Point", ["x", "y"])
p = P(1, 2)
print(p, p.x, p.y, p[0], len(p), tuple(p), p == P(1, 2), p._asdict(), p._replace(y=5), P._fields, P(y=1, x=0))
Q = collections.namedtuple("Q", "a b c", defaults=(7,))
print(Q(1, 2), Q(1, 2, 3).c)
x, y = p
print(x + y)
d = collections.deque([1, 2, 3], 4)
d.append(4); d.append(5); d.appendleft(0)
print(list(d), len(d), d.pop(), d.popleft(), list(d), bool(d), 2 in d, d[0])
d2 = collections.deque()
d2.extend("abc"); d2.rotate(1)
print(list(d2), bool(collections.deque()))
try:
    collections.deque().popleft()
except IndexError:
    print("IndexError")
od = collections.OrderedDict()
od["b"] = 1; od["a"] = 2; od["c"] = 3
print(list(od.keys()), list(od.items()), isinstance(od, dict), od["a"])
dd = collections.defaultdict(list)
dd["a"].append(1); dd["a"].append(2); dd["b"].append(3)
print(sorted(dd.items()), "z" in dd, len(dd))
cn = collections.defaultdict(int)
for ch in "hello":
    cn[ch] += 1
print(sorted(cn.items()))
c = collections.Counter("abracadabra")
print(c["a"], c["z"], c.most_common(2))

s = io.StringIO()
s.write("line one\n"); s.write("line two\n")
print("x", 1, file=s)
print(repr(s.getvalue()), s.tell())
s.seek(0)
print(repr(s.readline()), repr(s.read(4)), repr(s.read()), repr(s.read()))
s2 = io.StringIO("a\nb\nc")
print(list(s2), [l for l in io.StringIO("x\ny\n")])
b = io.BytesIO(b"\x01\x02\x03\x04")
print(b.read(2), b.read(), b.tell(), b.seek(1), b.read(1))
b.seek(0, 2); b.write(b"\x05"); print(b.getvalue())
buf = bytearray(3); b.seek(0); print(b.readinto(buf), buf)
with io.StringIO("hello") as f:
    print(f.read())
print(errno.ENOENT, errno.EEXIST, errno.EINVAL, errno.EAGAIN, errno.ETIMEDOUT, errno.errorcode[errno.ENOENT])
try:
    open("/nonexistent/x")
except OSError as e:
    print(e.errno == errno.ENOENT, e.args[0] == errno.ENOENT)

random.seed(42)
a = [random.randint(1, 6) for _ in range(200)]
print(min(a), max(a), sorted(set(a)))
r = [random.random() for _ in range(100)]
print(0.0 <= min(r), max(r) < 1.0, len(set(r)) > 90)
print(random.randrange(10) in range(10), random.randrange(5, 10, 2) in (5, 7, 9), random.choice("abc") in "abc", 0 <= random.getrandbits(8) < 256)
l = list(range(20)); random.shuffle(l); print(sorted(l) == list(range(20)), 1.0 <= random.uniform(1, 2) <= 2.0)
random.seed(7); u = random.getrandbits(32); random.seed(7); print(u == random.getrandbits(32))
