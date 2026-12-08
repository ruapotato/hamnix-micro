# collections: OrderedDict, namedtuple, deque, defaultdict, Counter
# (a dict keeps its insertion order)
OrderedDict = dict

class _Map:
    # a mapping over a dict (the built-in types are not subclassed)
    def __init__(self):
        self._d = {}

    def __setitem__(self, k, v):
        self._d[k] = v

    def __delitem__(self, k):
        del self._d[k]

    def __contains__(self, k):
        return k in self._d

    def __len__(self):
        return len(self._d)

    def __iter__(self):
        return iter(self._d)

    def __eq__(self, o):
        return self._d == (o._d if isinstance(o, _Map) else o)

    def keys(self):
        return self._d.keys()

    def values(self):
        return self._d.values()

    def items(self):
        return self._d.items()

    def get(self, k, default=None):
        return self._d.get(k, default)

    def pop(self, k, *default):
        return self._d.pop(k, *default)

    def setdefault(self, k, default=None):
        return self._d.setdefault(k, default)

    def clear(self):
        self._d.clear()

class defaultdict(_Map):
    def __init__(self, default_factory=None, *args, **kw):
        self._d = dict(*args, **kw)
        self.default_factory = default_factory

    def __getitem__(self, key):
        if key in self._d:
            return self._d[key]
        if self.default_factory is None:
            raise KeyError(key)
        v = self.default_factory()
        self._d[key] = v
        return v

    def update(self, *args, **kw):
        self._d.update(*args, **kw)

    def __repr__(self):
        return 'defaultdict(%r, %r)' % (self.default_factory, self._d)

class Counter(_Map):
    def __init__(self, iterable=None):
        self._d = {}
        if iterable is not None:
            self.update(iterable)

    def __getitem__(self, key):
        return self._d.get(key, 0)

    def update(self, iterable):
        d = self._d
        if isinstance(iterable, (dict, _Map)):
            for k in iterable:
                d[k] = d.get(k, 0) + iterable[k]
        else:
            for k in iterable:
                d[k] = d.get(k, 0) + 1

    def most_common(self, n=None):
        items = sorted(self._d.items(), key=lambda kv: -kv[1])
        return items if n is None else items[:n]

    def __repr__(self):
        return 'Counter(%r)' % (self._d,)

class deque:
    def __init__(self, iterable=(), maxlen=None, flags=0):
        self._d = list(iterable)
        self.maxlen = maxlen
        if maxlen is not None and len(self._d) > maxlen:
            self._d = self._d[len(self._d) - maxlen:]

    def append(self, x):
        self._d.append(x)
        if self.maxlen is not None and len(self._d) > self.maxlen:
            self._d.pop(0)

    def appendleft(self, x):
        self._d.insert(0, x)
        if self.maxlen is not None and len(self._d) > self.maxlen:
            self._d.pop()

    def pop(self):
        if not self._d:
            raise IndexError('pop from an empty deque')
        return self._d.pop()

    def popleft(self):
        if not self._d:
            raise IndexError('pop from an empty deque')
        return self._d.pop(0)

    def extend(self, it):
        for x in it:
            self.append(x)

    def extendleft(self, it):
        for x in it:
            self.appendleft(x)

    def clear(self):
        self._d = []

    def rotate(self, n=1):
        k = len(self._d)
        if k:
            n = n % k
            self._d = self._d[k - n:] + self._d[:k - n]

    def __len__(self):
        return len(self._d)

    def __bool__(self):
        return len(self._d) > 0

    def __iter__(self):
        return iter(self._d)

    def __getitem__(self, i):
        return self._d[i]

    def __setitem__(self, i, v):
        self._d[i] = v

    def __contains__(self, x):
        return x in self._d

    def __repr__(self):
        if self.maxlen is None:
            return 'deque(%r)' % (self._d,)
        return 'deque(%r, maxlen=%d)' % (self._d, self.maxlen)

def namedtuple(name, fields, defaults=None):
    if isinstance(fields, str):
        fields = fields.replace(',', ' ').split()
    fields = tuple(fields)
    nf = len(fields)
    dflt = tuple(defaults) if defaults is not None else ()

    class T:
        _fields = fields

        def __init__(self, *args, **kw):
            if len(args) > nf:
                raise TypeError('%s() takes %d positional arguments but %d were given' % (name, nf, len(args)))
            vals = list(args)
            for i in range(len(args), nf):
                f = fields[i]
                if f in kw:
                    vals.append(kw.pop(f))
                elif i >= nf - len(dflt):
                    vals.append(dflt[i - (nf - len(dflt))])
                else:
                    raise TypeError('%s() missing argument %r' % (name, f))
            if kw:
                raise TypeError('%s() got an unexpected keyword argument' % name)
            self._v = tuple(vals)

        def __getattr__(self, a):
            for i in range(nf):
                if fields[i] == a:
                    return self._v[i]
            raise AttributeError(a)

        def __getitem__(self, i):
            return self._v[i]

        def __len__(self):
            return nf

        def __iter__(self):
            return iter(self._v)

        def __eq__(self, o):
            return self._v == (o._v if isinstance(o, T) else o)

        def __hash__(self):
            return hash(self._v)

        def __repr__(self):
            return '%s(%s)' % (name, ', '.join(['%s=%r' % (fields[i], self._v[i]) for i in range(nf)]))

        def _asdict(self):
            return dict(zip(fields, self._v))

        def _replace(self, **kw):
            d = self._asdict()
            d.update(kw)
            return T(**d)

    T.__name__ = name
    return T
