# os.environ: the shell's environment as a mapping (the variables `export`
# sets, which a command started afterwards gets).  The os module's own
# functions do the work; this is made when os.environ is first asked for.
import os
class _Environ:
    def __getitem__(self, k):
        v = os.getenv(k)
        if v is None:
            raise KeyError(k)
        return v
    def __setitem__(self, k, v):
        os.putenv(k, v)
    def __delitem__(self, k):
        if os.getenv(k) is None:
            raise KeyError(k)
        os.unsetenv(k)
    def __contains__(self, k):
        return os.getenv(k) is not None
    def __iter__(self):
        return iter(self.keys())
    def __len__(self):
        return len(os._env())
    def keys(self):
        return [e.split("=", 1)[0] for e in os._env()]
    def values(self):
        return [e.split("=", 1)[1] for e in os._env()]
    def items(self):
        return [tuple(e.split("=", 1)) for e in os._env()]
    def get(self, k, d=None):
        return os.getenv(k, d)
    def setdefault(self, k, d):
        v = os.getenv(k)
        if v is None:
            os.putenv(k, d)
            return d
        return v
    def pop(self, k, *d):
        v = os.getenv(k)
        if v is None:
            if d:
                return d[0]
            raise KeyError(k)
        os.unsetenv(k)
        return v
    def update(self, d):
        for k in d:
            os.putenv(k, d[k])
    def copy(self):
        return dict(self.items())
    def __repr__(self):
        return "environ(" + repr(self.copy()) + ")"
environ = _Environ()
