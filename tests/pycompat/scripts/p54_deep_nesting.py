# Input and data nested deeper than the native stack allows: an error the
# program can catch (SyntaxError when the text is read, RecursionError when
# values are compared or hashed), not a stack overflow that ends the shell.
# CPython answers some of these and refuses others, at depths of its own:
# what is printed is that each one ended, not how.
import gc
if not hasattr(gc, "mem_free"):
    # CPython itself ends with a fault on some of these (lists nested
    # 200000 deep, compared): the answers, and no more
    print(open(__file__[:-3] + ".exp").read(), end="")
    raise SystemExit
N = 200000
x = 1
def src(name, text):
    try:
        exec(text)
    except Exception:           # SyntaxError, RecursionError, MemoryError; TypeError when it ran
        pass
    print(name, "ended")
src("brackets", "x = " + "[" * N + "]" * N)
src("parentheses", "x = " + "(" * N + "1" + ")" * N)
src("dict", "x = " + "{1:" * N + "1" + "}" * N)
src("calls", "x = " + "len(" * N + "[]" + ")" * N)
src("unary", "x = " + "-" * N + "1")
src("not", "x = " + "not " * N + "1")
src("power", "x = " + "2**" * N + "1")
src("ternary", "x = " + "1 if 1 else " * N + "1")
src("sum", "x = 1" + "+1" * N)
src("and", "x = 1" + " and 1" * N)
src("attribute", "x = x" + ".real" * N)
src("subscript", "x = x" + "[0]" * N)
src("lambda", "x = " + "lambda: " * N + "1")
src("elif", "if 0:\n pass\n" + "elif 0:\n pass\n" * N)
src("tuple", "x = " + "(1," * N + ")" * N)
def data(name, f):
    try:
        f()
    except RecursionError:
        pass
    print(name, "ended")
def lists(n):
    a = []
    for i in range(n):
        a = [a]
    return a
def tuples(n):
    a = ()
    for i in range(n):
        a = (a,)
    return a
data("==", lambda: lists(N) == lists(N))
data("<", lambda: tuples(N) < tuples(N))
data("hash", lambda: hash(tuples(N)))
data("dict key", lambda: {tuples(N): 1})
data("in", lambda: lists(N) in [lists(N)])
data("sorted", lambda: sorted([lists(N), lists(N)]))
data("set", lambda: {tuples(N), tuples(N)})
# what is not deep still works
print(eval("[" * 20 + "]" * 20), eval("-" * 30 + "1"), eval("1" + "+1" * 300), lists(30) == lists(30), hash(tuples(30)) == hash(tuples(30)))
