#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""pyfrozen.py DIR OUT.ad -- lib/py/frozen.ad from the modules in DIR
(lib/py/frozen/*.py): hamsh's modules that are written in Python and kept in
flash as their source text.  A module NAME.py is also importable as uNAME
(MicroPython's old names).  Comment lines and blank lines are left out of
the text and a level of indentation is one blank there (a line number in a
traceback of a frozen module counts the lines kept).  tests/run_all.sh checks that lib/py/frozen.ad is this script's
output."""
import os, sys

HEAD = '''# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# lib/py/frozen.ad -- hamsh's Python core: modules written in Python and
# kept in flash (compiled when first imported, like MicroPython's frozen
# modules).  MADE BY scripts/pyfrozen.py from lib/py/frozen/*.py: edit those.
# `machine` is MicroPython's hardware API as a thin layer over Hamnix
# Micro's device files (docs/devices.md): a pin is /dev/gpio/N, I2C is
# /dev/i2c/0/ctl and data, and so on.


def py_frozen(name: Ptr[uint8], n: uint64, len_out: Ptr[uint64]) -> Ptr[uint8]:
    # the source of a frozen module, null if there is none
%s    return cast[Ptr[uint8]](0)


def _eq(p: Ptr[uint8], n: uint64, s: Ptr[uint8]) -> int32:
    i: uint64 = 0
    while i < n:
        if s[i] != p[i] or s[i] == 0:
            return 0
        i = i + 1
    if s[n] != 0:
        return 0
    return 1


def _ret(s: Ptr[uint8], len_out: Ptr[uint64]) -> Ptr[uint8]:
    n: uint64 = 0
    while s[n] != 0:
        n = n + 1
    len_out[0] = n
    return s
'''


def text_of(path):
    keep = []
    for line in open(path, encoding="ascii").read().split("\n"):
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        # a level of indentation is one blank in the text (four in the file)
        n = len(line) - len(line.lstrip(" "))
        assert n % 4 == 0, (path, line)
        keep.append(" " * (n // 4) + line[n:])
    return "\n".join(keep) + "\n"


def lit(t):
    out = []
    for c in t:
        if c == "\n":
            out.append("\\n")
        elif c == "\\":
            out.append("\\\\")
        elif c == '"':
            out.append('\\"')
        else:
            assert 32 <= ord(c) < 127, repr(c)
            out.append(c)
    return "".join(out)


def main():
    d, outp = sys.argv[1], sys.argv[2]
    names = sorted(f[:-3] for f in os.listdir(d) if f.endswith(".py"))
    disp = ""
    fns = ""
    for n in names:
        disp += '    if _eq(name, n, "%s") != 0 or _eq(name, n, "u%s") != 0:\n        return _ret(_%s(), len_out)\n' % (n, n, n)
        fns += '\n\ndef _%s() -> Ptr[uint8]:\n    return "%s"\n' % (n, lit(text_of(os.path.join(d, n + ".py"))))
    open(outp, "w").write(HEAD % disp + fns)


main()
