import binascii, collections, io, errno, random, struct
P = collections.namedtuple("P", "x y")
s = io.StringIO()
print(P(1, 2), file=s)
d = collections.deque([1, 2, 3], 2)
try:
    open("/nonexistent/x")
    e = 0
except OSError as ex:
    e = ex.errno == errno.ENOENT
random.seed(1)
print(s.getvalue().strip(), list(d), e, binascii.hexlify(struct.pack("<H", 0x1234)), binascii.b2a_base64(b"hamnix"), 0 <= random.randint(0, 9) <= 9, b"a,b".split(b","), "%08.3f|{:,}".format(1234567) % 3.14159)
