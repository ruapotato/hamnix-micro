# io: StringIO and BytesIO (files in memory); open is the builtin
open = open

class _Mem:
    def __init__(self, init, empty):
        self._b = init
        self._e = empty
        self._p = 0
        self.closed = False

    def write(self, s):
        b = self._b
        p = self._p
        if p > len(b):
            b = b + self._pad(p - len(b))
        self._b = b[:p] + s + b[p + len(s):]
        self._p = p + len(s)
        return len(s)

    def read(self, n=-1):
        b = self._b
        p = self._p
        if n is None or n < 0:
            n = len(b)
        r = b[p:p + n]
        self._p = p + len(r)
        return r

    def readline(self, n=-1):
        b = self._b
        p = self._p
        e = b.find(self._nl, p)
        e = len(b) if e < 0 else e + 1
        if n is not None and n >= 0 and e - p > n:
            e = p + n
        self._p = e
        return b[p:e]

    def readlines(self):
        out = []
        while True:
            l = self.readline()
            if not l:
                return out
            out.append(l)

    def __iter__(self):
        return iter(self.readlines())

    def getvalue(self):
        return self._b

    def seek(self, pos, whence=0):
        if whence == 1:
            pos += self._p
        elif whence == 2:
            pos += len(self._b)
        self._p = max(0, pos)
        return self._p

    def tell(self):
        return self._p

    def truncate(self, size=None):
        if size is None:
            size = self._p
        self._b = self._b[:size]
        return size

    def flush(self):
        pass

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

class StringIO(_Mem):
    _nl = '\n'

    def __init__(self, init=''):
        _Mem.__init__(self, '' if isinstance(init, int) or init is None else init, '')

    def _pad(self, n):
        return '\0' * n

class BytesIO(_Mem):
    _nl = b'\n'

    def __init__(self, init=b''):
        _Mem.__init__(self, b'' if isinstance(init, int) or init is None else bytes(init), b'')

    def _pad(self, n):
        return bytes(n)

    def write(self, s):
        return _Mem.write(self, bytes(s))

    def readinto(self, buf):
        d = self.read(len(buf))
        for i in range(len(d)):
            buf[i] = d[i]
        return len(d)
