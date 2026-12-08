# json: dumps, dump, loads, load (CPython's and MicroPython's json)
_ESC = {'"': '\\"', '\\': '\\\\', '\n': '\\n', '\r': '\\r', '\t': '\\t', '\b': '\\b', '\f': '\\f'}

def _str(s, out):
    out.append('"')
    a = 0
    n = len(s)
    for i in range(n):
        c = s[i]
        o = ord(c)
        if c in _ESC or o < 32 or o > 126:
            if i > a:
                out.append(s[a:i])
            a = i + 1
            if c in _ESC:
                out.append(_ESC[c])
            elif o > 0xFFFF:
                o -= 0x10000
                out.append('\\u%04x\\u%04x' % (0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)))
            else:
                out.append('\\u%04x' % o)
    if n > a:
        out.append(s[a:])
    out.append('"')

def _enc(o, out, seps, ind, lvl):
    if o is None:
        out.append('null')
    elif o is True:
        out.append('true')
    elif o is False:
        out.append('false')
    elif isinstance(o, str):
        _str(o, out)
    elif isinstance(o, int):
        out.append(str(o))
    elif isinstance(o, float):
        if o != o:
            out.append('NaN')
        elif o == float('inf'):
            out.append('Infinity')
        elif o == -float('inf'):
            out.append('-Infinity')
        else:
            out.append(repr(o))
    elif isinstance(o, (list, tuple)):
        if not o:
            out.append('[]')
            return
        out.append('[')
        first = True
        for v in o:
            if not first:
                out.append(seps[0])
            first = False
            if ind is not None:
                out.append('\n' + ind * (lvl + 1))
            _enc(v, out, seps, ind, lvl + 1)
        if ind is not None:
            out.append('\n' + ind * lvl)
        out.append(']')
    elif isinstance(o, dict):
        if not o:
            out.append('{}')
            return
        out.append('{')
        first = True
        for k in o:
            if not first:
                out.append(seps[0])
            first = False
            if ind is not None:
                out.append('\n' + ind * (lvl + 1))
            if isinstance(k, str):
                _str(k, out)
            elif k is None or k is True or k is False or isinstance(k, (int, float)):
                t = []
                _enc(k, t, seps, None, 0)
                _str(t[0], out)
            else:
                raise TypeError('keys must be str, int, float, bool or None')
            out.append(seps[1])
            _enc(o[k], out, seps, ind, lvl + 1)
        if ind is not None:
            out.append('\n' + ind * lvl)
        out.append('}')
    else:
        raise TypeError('Object of type %s is not JSON serializable' % type(o).__name__)

def dumps(obj, separators=None, indent=None):
    if isinstance(indent, int):
        indent = ' ' * indent
    if separators is None:
        separators = (',' if indent is not None else ', ', ': ')
    out = []
    _enc(obj, out, separators, indent, 0)
    return ''.join(out)

def dump(obj, stream, separators=None, indent=None):
    stream.write(dumps(obj, separators, indent))

_WS = ' \t\n\r'
_NUM = '+-0123456789.eE'
_UNESC = {'"': '"', '\\': '\\', '/': '/', 'n': '\n', 'r': '\r', 't': '\t', 'b': '\b', 'f': '\f'}

def _err(s, i):
    raise ValueError('syntax error in JSON (char %d)' % i)

def _ws(s, i):
    n = len(s)
    while i < n and s[i] in _WS:
        i += 1
    return i

def _dstr(s, i):
    out = []
    while True:
        q = s.find('"', i)
        if q < 0:
            _err(s, i)
        b = s.find('\\', i, q)
        if b < 0:
            out.append(s[i:q])
            return ''.join(out), q + 1
        out.append(s[i:b])
        c = s[b + 1:b + 2]
        if c == 'u':
            o = int(s[b + 2:b + 6], 16)
            i = b + 6
            if 0xD800 <= o < 0xDC00 and s[i:i + 2] == '\\u':
                lo = int(s[i + 2:i + 6], 16)
                if 0xDC00 <= lo < 0xE000:
                    o = 0x10000 + ((o - 0xD800) << 10) + (lo - 0xDC00)
                    i += 6
            out.append(chr(o))
        elif c in _UNESC:
            out.append(_UNESC[c])
            i = b + 2
        else:
            _err(s, b)

def _val(s, i):
    i = _ws(s, i)
    c = s[i:i + 1]
    if c == '"':
        return _dstr(s, i + 1)
    if c == '{':
        d = {}
        i = _ws(s, i + 1)
        if s[i:i + 1] == '}':
            return d, i + 1
        while True:
            i = _ws(s, i)
            if s[i:i + 1] != '"':
                _err(s, i)
            k, i = _dstr(s, i + 1)
            i = _ws(s, i)
            if s[i:i + 1] != ':':
                _err(s, i)
            v, i = _val(s, i + 1)
            d[k] = v
            i = _ws(s, i)
            c = s[i:i + 1]
            if c == '}':
                return d, i + 1
            if c != ',':
                _err(s, i)
            i += 1
    if c == '[':
        l = []
        i = _ws(s, i + 1)
        if s[i:i + 1] == ']':
            return l, i + 1
        while True:
            v, i = _val(s, i)
            l.append(v)
            i = _ws(s, i)
            c = s[i:i + 1]
            if c == ']':
                return l, i + 1
            if c != ',':
                _err(s, i)
            i += 1
    if s.startswith('true', i):
        return True, i + 4
    if s.startswith('false', i):
        return False, i + 5
    if s.startswith('null', i):
        return None, i + 4
    if s.startswith('NaN', i):
        return float('nan'), i + 3
    if s.startswith('Infinity', i):
        return float('inf'), i + 8
    if s.startswith('-Infinity', i):
        return -float('inf'), i + 9
    j = i
    n = len(s)
    while j < n and s[j] in _NUM:
        j += 1
    if j == i:
        _err(s, i)
    t = s[i:j]
    try:
        if '.' in t or 'e' in t or 'E' in t:
            return float(t), j
        return int(t), j
    except ValueError:
        _err(s, i)

def loads(s):
    if isinstance(s, (bytes, bytearray)):
        s = bytes(s).decode()
    v, i = _val(s, 0)
    if _ws(s, i) != len(s):
        _err(s, i)
    return v

def load(stream):
    return loads(stream.read())
