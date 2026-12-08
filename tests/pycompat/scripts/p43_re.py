# re: what scripts do with it (CPython's output is the reference)
import re

m = re.match(r"(\w+)=(\d+)", "temp=23 C")
print(m.group(0), m.group(1), m.group(2), m.groups(), m.span(), m.start(2), m.end(2), m[1])
print(re.match(r"\d+", "abc"), re.search(r"\d+", "abc 123 def").group(), re.search("x", "abc"))
print(re.findall(r"\d+", "a1 b22 c333"), re.findall(r"(\w)(\d)", "a1 b2"), re.findall(r"a(b)?", "ab a"))
print(re.sub(r"\s+", " ", "a   b \t c"), re.sub(r"(\w+)@(\w+)", r"\2 at \1", "joe@example"), re.sub("a", "b", "aaaa", count=2))
print(re.sub(r"\d", lambda m: str(int(m.group()) * 2), "a1b2c3"), re.subn("x", "y", "xxa"), re.sub(r"(?P<n>\d)", r"<\g<n>>", "a1"))
print(re.split(r",\s*", "a, b,c,   d"), re.split(r"(-)", "a-b-c"), re.split(",", "a,b,c", maxsplit=1), re.split("x", "abc"))
r = re.compile(r"^([A-Z]+)(\d{2,4})?$")
for t in ("AB12", "AB1", "ab12", "XYZ", "A12345", "Q9999"):
    m = r.match(t)
    print(t, m.groups() if m else None)
print(re.match(r"a.*c", "abcabc").group(), re.match(r"a.*?c", "abcabc").group(), re.match(r"a+?", "aaa").group(), re.match(r"a??b", "ab").group())
print(re.match(r"(a|bc|b)+d", "abcbd").group(), re.match(r"(?:ab)+", "ababab").group(), re.match(r"x{2}y{1,2}z{0,}", "xxyyzzz").group())
print(re.match(r"[a-c\d_-]+", "a1_-cz").group(), re.match(r"[^,]+", "ab,cd").group(), re.match(r"[]x]+", "]x]y").group(), re.match(r"[\]\\]+", "]\\a").group())
print(re.search(r"\bcat\b", "concat cat catalog").start(), re.findall(r"\b\w", "ab cd e"), re.findall(r"\Bb", "ab b"))
print(re.match(r"\.\*\+\?\(\)\[\]\{\}\^\$\|\\", ".*+?()[]{}^$|\\") is not None, re.escape("a.b*c"), re.match(re.escape("1+1=2?"), "1+1=2?") is not None)
print(re.match("hello", "HeLLo", re.I).group(), re.findall("[a-c]+", "ABCabc", re.IGNORECASE), re.search("^b", "a\nb", re.M).start(), re.match("a.b", "a\nb", re.S).group())
print(re.match("a.b", "a\nb"), re.search("b$", "ab\n").start(), re.findall("^\\w", "ab\ncd", re.M), re.findall("\\w$", "ab\ncd", re.M))
m = re.search(r"(?P<key>\w+):\s*(?P<val>[^;]+)", "x; name: hamnix micro; y")
print(m.group("key"), m.group("val"), m.groupdict(), m.group("key", "val"), m.re.groups, sorted(m.re.groupindex.items()))
print(re.fullmatch(r"\d+", "123") is not None, re.fullmatch(r"\d+", "123a"), re.match(r"(a)|(b)", "b").groups(), re.match(r"(a)?b", "b").group(1))
print([m.span() for m in re.finditer(r"a*", "baac")], re.sub("a*", "-", "baac"), re.findall(r"", "ab"))
print(re.match(r"(\d+)\.(\d+)\.(\d+)\.(\d+)$", "192.168.1.20").groups(), re.match(r"\s*([+-]?\d+(?:\.\d*)?)\s*(\w*)", "  -12.5 mV").groups())
print(re.match(r"\x41\t\n", "A\t\n") is not None, re.match(r"[\x30-\x39]+", "0129a").group(), re.match(r"\w+", "héllo wörld").group())
print(re.sub(r"(a)(b)?", r"[\1|\2]", "ab a"), re.sub(r"\\", "/", "a\\b"), re.sub("x", r"\n", "axb") == "a\nb", re.sub("x", "\\\\", "axb"))
for bad in ("(", "a)", "*a", "[a", "a(?<x)"):
    try:
        re.compile(bad)
        print("no error", bad)
    except re.error:
        print("re.error")
try:
    re.match("(a)", "a").group(2)
except IndexError:
    print("IndexError")
line = "GET /index.html HTTP/1.1"
method, path, ver = re.match(r"(\w+) (\S+) HTTP/(\d\.\d)", line).groups()
print(method, path, ver)
print(re.compile("a|b").pattern, repr(re.match("ab", "abc")))
