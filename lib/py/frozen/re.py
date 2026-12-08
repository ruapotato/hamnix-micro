# re: regular expressions (a backtracking matcher over a small program).
# compile match search fullmatch sub subn split findall finditer escape;
# . ^ $ * + ? {m,n} and their lazy forms, [...] classes, ( ) groups,
# (?: ), (?P<name> ), |, \d \w \s \D \W \S \b \B; flags I, M, S.
I = IGNORECASE = 2
M = MULTILINE = 8
S = DOTALL = 16

_CHAR = 0
_ANY = 1
_SET = 2
_SPLIT = 3
_JMP = 4
_SAVE = 5
_BOL = 6
_EOL = 7
_WORDB = 8
_MATCH = 9

class error(Exception):
    pass

_DIG = [(48, 57)]
_WRD = [(48, 57), (65, 90), (95, 95), (97, 122), (192, 0x10FFFF)]
_SPC = [(9, 13), (32, 32)]

def _cls(c):
    if c == 'd':
        return _DIG, False
    if c == 'D':
        return _DIG, True
    if c == 'w':
        return _WRD, False
    if c == 'W':
        return _WRD, True
    if c == 's':
        return _SPC, False
    if c == 'S':
        return _SPC, True
    return None

_ESCC = {'n': '\n', 't': '\t', 'r': '\r', 'f': '\f', 'v': '\v', 'a': '\a', '0': '\0'}

class _C:
    # the parser: pattern text to a program (a list of tuples, jumps relative)
    def __init__(self, p, flags):
        self.p = p
        self.i = 0
        self.ng = 1
        self.names = {}
        self.ic = (flags & 2) != 0

    def alt(self):
        a = self.seq()
        while self.i < len(self.p) and self.p[self.i] == '|':
            self.i += 1
            b = self.seq()
            a = [(_SPLIT, 1, len(a) + 2)] + a + [(_JMP, len(b) + 1)] + b
        return a

    def seq(self):
        out = []
        p = self.p
        while self.i < len(p) and p[self.i] != '|' and p[self.i] != ')':
            a = self.atom()
            while self.i < len(p) and p[self.i] in '*+?{':
                c = p[self.i]
                lo = 0
                hi = -1
                if c == '{':
                    e = p.find('}', self.i)
                    body = p[self.i + 1:e] if e > 0 else ''
                    parts = body.split(',')
                    if e < 0 or not parts[0].isdigit() or len(parts) > 2 or (len(parts) == 2 and parts[1] != '' and not parts[1].isdigit()):
                        break
                    lo = int(parts[0])
                    hi = lo if len(parts) == 1 else (int(parts[1]) if parts[1] else -1)
                    self.i = e + 1
                else:
                    self.i += 1
                    if c == '+':
                        lo = 1
                    elif c == '?':
                        hi = 1
                lazy = self.i < len(p) and p[self.i] == '?'
                if lazy:
                    self.i += 1
                a = self.rep(a, lo, hi, lazy)
            out += a
        return out

    def rep(self, a, lo, hi, lazy):
        n = len(a)
        out = []
        for _ in range(lo):
            out += a
        if hi < 0:
            if lazy:
                out += [(_SPLIT, n + 2, 1)] + a + [(_JMP, -(n + 1))]
            else:
                out += [(_SPLIT, 1, n + 2)] + a + [(_JMP, -(n + 1))]
        else:
            # (a(a(a)?)?)?
            opt = []
            for _ in range(hi - lo):
                body = a + opt
                if lazy:
                    opt = [(_SPLIT, len(body) + 1, 1)] + body
                else:
                    opt = [(_SPLIT, 1, len(body) + 1)] + body
            out += opt
        return out

    def atom(self):
        p = self.p
        c = p[self.i]
        self.i += 1
        if c == '(':
            g = -1
            if p.startswith('?:', self.i):
                self.i += 2
            elif p.startswith('?P<', self.i):
                e = p.find('>', self.i)
                g = self.ng
                self.names[p[self.i + 3:e]] = g
                self.ng += 1
                self.i = e + 1
            elif p.startswith('?', self.i):
                raise error('unsupported group (?' + p[self.i + 1:self.i + 2])
            else:
                g = self.ng
                self.ng += 1
            a = self.alt()
            if self.i >= len(p) or p[self.i] != ')':
                raise error('missing )')
            self.i += 1
            if g >= 0:
                a = [(_SAVE, 2 * g)] + a + [(_SAVE, 2 * g + 1)]
            return a
        if c == '.':
            return [(_ANY,)]
        if c == '^':
            return [(_BOL,)]
        if c == '$':
            return [(_EOL,)]
        if c == '[':
            return [self.cset()]
        if c == '*' or c == '+' or c == '?':
            raise error('nothing to repeat')
        if c == '\\':
            if self.i >= len(p):
                raise error('bad escape (end of pattern)')
            c = p[self.i]
            self.i += 1
            k = _cls(c)
            if k:
                return [(_SET, k[0], k[1])]
            if c == 'b':
                return [(_WORDB, True)]
            if c == 'B':
                return [(_WORDB, False)]
            c = self.esc(c)
        return [self.lit(c)]

    def esc(self, c):
        if c == 'x':
            v = int(self.p[self.i:self.i + 2], 16)
            self.i += 2
            return chr(v)
        return _ESCC.get(c, c)

    def lit(self, c):
        if self.ic and c.lower() != c.upper():
            return (_SET, [(ord(c.lower()), ord(c.lower())), (ord(c.upper()), ord(c.upper()))], False)
        return (_CHAR, c)

    def cset(self):
        p = self.p
        neg = False
        if p.startswith('^', self.i):
            neg = True
            self.i += 1
        rs = []
        first = True
        while True:
            if self.i >= len(p):
                raise error('unterminated character set')
            c = p[self.i]
            self.i += 1
            if c == ']' and not first:
                break
            first = False
            if c == '\\':
                c = p[self.i]
                self.i += 1
                k = _cls(c)
                if k:
                    if k[1]:
                        # a negated class inside a set: its complement's ranges
                        lo = 0
                        for a, b in k[0]:
                            if a > lo:
                                rs.append((lo, a - 1))
                            lo = b + 1
                        rs.append((lo, 0x10FFFF))
                    else:
                        rs += k[0]
                    continue
                c = self.esc(c)
            lo = ord(c)
            hi = lo
            if p.startswith('-', self.i) and self.i + 1 < len(p) and p[self.i + 1] != ']':
                self.i += 1
                c = p[self.i]
                self.i += 1
                if c == '\\':
                    c = p[self.i]
                    self.i += 1
                    c = self.esc(c)
                hi = ord(c)
            rs.append((lo, hi))
            if self.ic:
                for o in range(lo, min(hi, 122) + 1):
                    ch = chr(o)
                    if ch.lower() != ch.upper():
                        rs.append((ord(ch.lower()), ord(ch.lower())))
                        rs.append((ord(ch.upper()), ord(ch.upper())))
        return (_SET, rs, neg)

def _isw(c):
    o = ord(c)
    return 48 <= o <= 57 or 65 <= o <= 90 or o == 95 or 97 <= o <= 122 or o >= 192

def _run(prog, s, i, ncap, flags, end):
    # the captures if prog matches s at i (ending at `end` when it is not None), else None
    n = len(s)
    caps = [-1] * ncap
    caps[0] = i
    stack = []
    pc = 0
    sp = i
    ml = (flags & 8) != 0
    da = (flags & 16) != 0
    while True:
        op = prog[pc]
        t = op[0]
        ok = True
        if t == _CHAR:
            if sp < n and s[sp] == op[1]:
                pc += 1
                sp += 1
                continue
            ok = False
        elif t == _SET:
            ok = False
            if sp < n:
                o = ord(s[sp])
                for a, b in op[1]:
                    if a <= o <= b:
                        ok = True
                        break
                if op[2]:
                    ok = not ok
            if ok:
                pc += 1
                sp += 1
                continue
        elif t == _ANY:
            if sp < n and (da or s[sp] != '\n'):
                pc += 1
                sp += 1
                continue
            ok = False
        elif t == _SPLIT:
            stack.append((pc + op[2], sp))
            pc += op[1]
            continue
        elif t == _JMP:
            pc += op[1]
            continue
        elif t == _SAVE:
            stack.append((-1, op[1], caps[op[1]]))
            caps[op[1]] = sp
            pc += 1
            continue
        elif t == _BOL:
            ok = sp == 0 or (ml and s[sp - 1] == '\n')
        elif t == _EOL:
            ok = sp == n or (sp == n - 1 and s[sp] == '\n') or (ml and s[sp] == '\n')
        elif t == _WORDB:
            a = sp > 0 and _isw(s[sp - 1])
            b = sp < n and _isw(s[sp])
            ok = (a != b) == op[1]
        else:
            if end is None or sp == end:
                caps[1] = sp
                return caps
            ok = False
        if ok:
            pc += 1
            continue
        # back to the last choice, undoing the captures made since
        while True:
            if not stack:
                return None
            e = stack.pop()
            if e[0] < 0:
                caps[e[1]] = e[2]
            else:
                pc = e[0]
                sp = e[1]
                break

class Match:
    def __init__(self, r, s, caps):
        self.re = r
        self.string = s
        self._c = caps

    def _ix(self, g):
        if isinstance(g, str):
            if g not in self.re.groupindex:
                raise IndexError('no such group')
            g = self.re.groupindex[g]
        if g < 0 or g >= self.re.groups + 1:
            raise IndexError('no such group')
        return g

    def group(self, *gs):
        if not gs:
            gs = (0,)
        out = []
        for g in gs:
            g = self._ix(g)
            a = self._c[2 * g]
            b = self._c[2 * g + 1]
            out.append(None if a < 0 or b < 0 else self.string[a:b])
        return out[0] if len(out) == 1 else tuple(out)

    def __getitem__(self, g):
        return self.group(g)

    def groups(self, default=None):
        out = []
        for g in range(1, self.re.groups + 1):
            v = self.group(g)
            out.append(default if v is None else v)
        return tuple(out)

    def groupdict(self, default=None):
        d = {}
        for k in self.re.groupindex:
            v = self.group(k)
            d[k] = default if v is None else v
        return d

    def start(self, g=0):
        return self._c[2 * self._ix(g)]

    def end(self, g=0):
        return self._c[2 * self._ix(g) + 1]

    def span(self, g=0):
        return (self.start(g), self.end(g))

    def __repr__(self):
        return '<re.Match object; span=%r, match=%r>' % (self.span(), self.group())

class Pattern:
    def __init__(self, pattern, flags):
        c = _C(pattern, flags)
        prog = c.alt()
        if c.i < len(pattern):
            raise error('unbalanced parenthesis')
        self._prog = prog + [(_MATCH,)]
        self.pattern = pattern
        self.flags = flags
        self.groups = c.ng - 1
        self.groupindex = c.names

    def _at(self, s, i, end=None):
        caps = _run(self._prog, s, i, 2 * (self.groups + 1), self.flags, end)
        if caps is None:
            return None
        return Match(self, s, caps)

    def match(self, s, pos=0):
        return self._at(s, pos)

    def fullmatch(self, s, pos=0):
        return self._at(s, pos, len(s))

    def search(self, s, pos=0):
        n = len(s)
        while pos <= n:
            m = self._at(s, pos)
            if m is not None:
                return m
            pos += 1
        return None

    def finditer(self, s, pos=0):
        out = []
        n = len(s)
        while pos <= n:
            m = self.search(s, pos)
            if m is None:
                break
            out.append(m)
            pos = m.end() if m.end() > m.start() else m.end() + 1
        return iter(out)

    def findall(self, s, pos=0):
        out = []
        for m in self.finditer(s, pos):
            if self.groups == 0:
                out.append(m.group())
            elif self.groups == 1:
                out.append(m.group(1) or '')
            else:
                out.append(m.groups(''))
        return out

    def split(self, s, maxsplit=0):
        out = []
        a = 0
        k = 0
        for m in self.finditer(s):
            if maxsplit and k >= maxsplit:
                break
            out.append(s[a:m.start()])
            for g in range(1, self.groups + 1):
                out.append(m.group(g))
            a = m.end()
            k += 1
        out.append(s[a:])
        return out

    def subn(self, repl, s, count=0):
        out = []
        a = 0
        k = 0
        for m in self.finditer(s):
            if count and k >= count:
                break
            out.append(s[a:m.start()])
            out.append(repl(m) if callable(repl) else _expand(repl, m))
            a = m.end()
            k += 1
        out.append(s[a:])
        return ''.join(out), k

    def sub(self, repl, s, count=0):
        return self.subn(repl, s, count)[0]

def _expand(t, m):
    if '\\' not in t:
        return t
    out = []
    i = 0
    n = len(t)
    while i < n:
        c = t[i]
        i += 1
        if c != '\\' or i >= n:
            out.append(c)
            continue
        c = t[i]
        i += 1
        if c == 'g' and t.startswith('<', i):
            e = t.find('>', i)
            name = t[i + 1:e]
            i = e + 1
            out.append(m.group(int(name) if name.isdigit() else name) or '')
        elif c.isdigit():
            out.append(m.group(int(c)) or '')
        else:
            out.append(_ESCC.get(c, c) if c != '0' else '\0')
    return ''.join(out)

_cache = {}

def compile(pattern, flags=0):
    if isinstance(pattern, Pattern):
        return pattern
    k = (pattern, flags)
    r = _cache.get(k)
    if r is None:
        if len(_cache) >= 8:
            _cache.clear()
        r = Pattern(pattern, flags)
        _cache[k] = r
    return r

def match(pattern, s, flags=0):
    return compile(pattern, flags).match(s)

def fullmatch(pattern, s, flags=0):
    return compile(pattern, flags).fullmatch(s)

def search(pattern, s, flags=0):
    return compile(pattern, flags).search(s)

def sub(pattern, repl, s, count=0, flags=0):
    return compile(pattern, flags).sub(repl, s, count)

def subn(pattern, repl, s, count=0, flags=0):
    return compile(pattern, flags).subn(repl, s, count)

def split(pattern, s, maxsplit=0, flags=0):
    return compile(pattern, flags).split(s, maxsplit)

def findall(pattern, s, flags=0):
    return compile(pattern, flags).findall(s)

def finditer(pattern, s, flags=0):
    return compile(pattern, flags).finditer(s)

def escape(s):
    out = []
    for c in s:
        if c in '.^$*+?{}[]\\|()# \t\n\r\v\f-&~':
            out.append('\\')
        out.append(c)
    return ''.join(out)
