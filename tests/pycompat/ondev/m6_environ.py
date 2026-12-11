# os.getenv, os.environ, os.putenv, os.unsetenv are the shell's own
# environment (lib/py/io.ad, lib/py/frozen/_osenv.py): a command started
# afterwards sees a change, `export` is seen here, a variable of the
# language is not in it
import os
r = [os.getenv("PATH") is not None, os.getenv("M6_NONE"), os.getenv("M6_NONE", "d")]
os.environ["M6_A"] = "one"
c = $(hamsh -c 'echo $M6_A')
r.append(str(c).strip())
export M6_B=two
r.append(os.environ["M6_B"])
os.putenv("M6_B", "three")
c = $(env | grep M6_B)
r.append(str(c).strip())
x = 5
r.append(["M6_A" in os.environ, "x" in os.environ, "M6_A" in list(os.environ), len(os.environ) == len(os.environ.keys())])
del os.environ["M6_A"]
os.unsetenv("M6_B")
c = $(env | grep -c M6_)
r.append(str(c).strip())
r.append([os.getenv("M6_A"), os.environ.get("M6_B", 0)])
try:
    os.environ["M6_A"]
except KeyError as e:
    r.append(repr(e))
try:
    os.putenv("M6=", "v")
except ValueError:
    r.append("ValueError")
print(r)
