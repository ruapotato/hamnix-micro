<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# The hamsh language

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

David, 2026-12-04: hamsh is **one language: Python, with commands in it**.
A line typed at the prompt and a script follow the same grammar; a command
is a value; MicroPython programs run with small edits at most. There is no
separate Python mode, no `py` command and no `sh()`.

```
files = ls /bin                      # a command's output, as a value
for f in files.lines[:3] {           # a block in braces ...
    echo first $f
}
for i in range(2)                    # ... or indented, the colon optional
    print("turn", i)
n = len(files.lines) ; echo $n programs
if cat /etc/hostname > /dev/null { echo there is a host name }
```

The QEMU boards and the Teensy run it on the language engine (`lib/py`);
the Feather runs the shell as it was before 2026-12-04 until the engine
fits there too (section 9).

## 1. A line: a statement, an expression or a command

How a line (or a statement inside a block) is read:

| the line starts with | it is | example |
|--|--|--|
| a keyword | that Python statement | `for f in files`, `def f(x) { }`, `import os` |
| `name =`, `name +=` ..., `a, b =` | an assignment | `x = 6 * 7` |
| `name(`, `name.`, `name[` (no blank), a literal, `(`, `-`, `~x` | an expression; at the prompt its value is shown (not `None`) | `len(files)`, `"ab" * 3` |
| a name alone | the variable's value if it is one, else the command | `x`, `ls` |
| a name and an operator with blanks (`a + b`, `a << 1`, `ls > out`) | the expression when the name is a variable, else the command | |
| anything else | a command with arguments | `ls -l /tmp`, `grep x f \| wc -l &` |
| `/`, `./`, `~/`, `$`, `>`, `<`, `\|`, `;`, `!`, a backquote | a command line | `./run.sh`, `$cmd arg` (a redirection alone, `> /tmp/empty`, is "parse error: empty command": `echo -n > /tmp/empty`) |

A command line is the shell's: pipes, redirections (`>`, `>>`, `<`,
`2>`, `2>&1`), `&` and jobs, globs, here-documents (`<<`, `<<-`, quoted end
words are not expanded), `cd`, `bind`, `mount`, `export`, aliases ...
(handbook 8.5, 8.6). **Its arguments are words**: `tr 0-9 a-j`, `echo 007
1e3` pass the text as typed, never numbers.
Punctuation that a POSIX shell takes as plain characters is plain in a
command's arguments too (since 2026-12-11; `!` since 2026-12-15: `echo
Hello!`): `, : . + % ^ @ = [ ] !`, alone
or inside a word: `echo Hello David, the panel works`, `cut -f 1,3`, `cut
-d :`, `date +%s`, `echo [x]`, `echo $a=$b`, `echo $a: done`, `echo a + b`.
Each was "parse error: unexpected token after command" before. Which lines
are commands is unchanged, and so are the cases left as they were: such a
character glued to the command word itself (`ls,x`) is still that error,
and **a line that ends in `:`** (`echo Note:`) is still read as the start
of an indented block: quote it (`echo "Note:"`).

**A redirection's target is a word like any argument** (since 2026-12-11):
`> /tmp/m$i.svc`, `>> ${dir}/log`, `< /tmp/"my file".txt`, `2> /tmp/a,b`.
Before, the target was cut at the first `$`, quote or punctuation mark:
`echo x > /tmp/m$i.svc` wrote `x 7.svc` to `/tmp/m`. Fixed with it: a
`"..."` part inside a word no longer overwrites what the word has before
it (`echo x"a"` printed `aa`; it prints `xa`).

**A word is its bytes** (since 2026-12-15): a character outside ASCII is a
letter of a word (`echo héllo`, `cat résumé.txt`; the command line's lexer
skipped every byte from 128 up, so `héllo` arrived as `hllo` and the file
was looked for under another name), and a backslash takes the next
character as it is, a blank too (`cat my\ file.txt`, `echo a\$b`; Tab
completes a name with a blank that way). Inside `"..."` a `\n` and a `\t`
are a line feed and a tab and a backslash before anything else is dropped;
inside `'...'` nothing is special.

**A word put together from parts may be 1023 bytes long** (`$x$x`,
`"$x and $y"`, `${x}.txt`): a longer one is refused with a message and the
command is not run (since 2026-12-15; until then it was cut at 1023 bytes
and the command ran with the shortened word). One `$name` or one quoted
text alone has no such limit.

`V=x cmd ARGS` (no blanks around the `=`) gives `cmd` the environment
variable `V` for that one command, as in sh. `x=5` alone, or `x=a + b`, is
the Python assignment.

## 2. Commands are values

* A name that is no variable but a command runs it when an expression
  needs its value: `w = whoami`. After `=`, a name followed by words is a
  command line: `files = ls -l /tmp`, `n = cat f | wc -l`.
* `$( command )` is the explicit capture, inside an expression or a
  command line: `c = $(date)`, `echo today: $(date)`. It is command capture
  only (`$(a + b)` runs a command named `a`; write `a + b`).
* The value is a **command result**: it is the list of its lines (without
  their newlines) for iterating, indexing, slicing, `in` and `reversed()`, `str()` the whole output, it is true when the status is
  0, `.status`, `.lines`, `.text`; `len()` counts the lines; comparing it
  with a str compares the output with its last newline taken off
  (`n == "41"`); `int(n)`, `float(n)`, and the str methods (`n.strip()`,
  `n.split()`) work on the output.
* `status` is the last command's exit status (`echo $status`).

## 3. Names

Names are variables first, then commands. A variable that hides a command
says so: after `ls = 3`, `ls -l` gives `NameError: ls is a variable here,
not a command (del ls to run the command)`. A name that is neither gives
`NameError: x: not a variable or command`.

## 4. Values in a command line

* `$name` is the variable's value (a variable of the language, else one
  the shell set: `read v`, the environment; a name that is neither is
  empty). `${name}` is the same, as in sh (since 2026-12-15; it was the
  expression `name`, so `${HOME}` was a NameError while `$HOME` was the
  environment's). `${expr}` is any other expression's value: `echo ${x +
  1}`, `${len(x)}`, `${x.upper()}`. `$?` is `$status`, inside `"..."` too.
* A value goes in as **one word**, inside `"..."` too, never globbed or
  split. A list, tuple, iterator, range or set gives one word an item:
  `printf '[%s]\n' $words`.
* `${name:-word}`, `${name:+word}`, `${name:=word}` are sh's.
* A value of any length goes in whole. Until 2026-12-16 one made on the
  same line as the command, when the shell's strings had to grow for it,
  could arrive empty (`x = "abcdefghij" * 500 ; echo $x | wc -c` as the
  first line of a session printed 1): the language's heap lies beside the
  shell's strings and moved while the value was copied out of it
  (`hamsh.ad` `_str_intern_py`).

## 4a. A command as a condition

`if`, `elif` and `while` take an expression, as in Python, or a command
with its arguments (since 2026-12-15):

```
if grep -q root /etc/passwd { echo there }
if not ping -c 1 192.168.7.1 > /dev/null { echo no network }
while not cat /sd/ready 2> /dev/null { sleep 1 }
if cmp -s a b:
    echo the same
```

The command runs as a statement does (its output is shown; redirect what
is not wanted) and the condition is true when its status is 0. It ends at
the block's `{` (a blank before it) or at the line's end, without the
colon there. The rule that tells a command from an expression is the one
after `=` (section 2): a name followed by words. A variable in that place
is an error that says so (`if x -1 {`: `x is a variable here, not a
command`; write `x - 1`). Until 2026-12-15 only a command's name alone
(`if ok_cmd { }`) or `$( )` could be a condition, and the first example of
this page was `SyntaxError: expected ':'`.

## 4b. A function as a stage of a pipeline

A function of `__main__` is a stage of a pipeline like a command (since
2026-12-16, emulator only):

```
def numbered(prefix) { n = 0 ; while True { try { l = input() } except EOFError { break } ; n += 1 ; print(prefix, n, l) } }
cat notes.txt | numbered "#" | tail -3
def lines() { for i in range(300) { echo line $i } }
lines | wc -l
```

The stage's words are its arguments (str), its standard input and output
the stage's (`print`, `input()`, and the commands it runs);
its status is what it returns if that is an int, else 0, 1 after an
exception (the traceback is said), a `sys.exit` code (the stage ends, not
the shell). The shell calls it itself, after starting the programs it
writes to; between two stages the shell runs (a function, a built-in
command) the link is a file in `/tmp`, so such a pipeline does not stream.
When its reader stops reading (`lines | head -2`) the function is stopped
without a word. Only in a pipeline: `f a b` alone is still `NameError: f is
a variable here`, and `n = f | wc -l` is Python's `|` (write `n = $(f |
wc -l)`). How it works: handbook section 17, "A pipeline's stages that the
shell runs".

## 5. Blocks

A compound statement's body is

* `{ ... }`, the brace on the same line or the next: `if x > 1 { echo big }
  else { echo small }`; statements inside are separated by newlines or `;`
  (in braces a `;` may be followed by another compound statement), or
* indented, after a colon or without one (`for i in xs` and an indented
  body).

At the prompt an indented block ends with an empty line, a braced one at
its `}`.

**A block is not a command.** It is run by this shell, statement by
statement, so it cannot be put in the background, piped or redirected as a
whole, as sh's `for ...; done &` or `done | wc` can. `for i in range(200) {
cp a b ; rm b } &` is `SyntaxError: a block cannot be followed by & (hamsh
-c 'TEXT' & runs TEXT in a shell in the background)`, and a `|`, `>` or `<`
behind the closing brace is `SyntaxError: a block cannot be piped or
redirected as a whole (pipe or redirect the commands inside it)`, both
before anything of the block has run (since 2026-12-15; `&` was `invalid
syntax`, and with `|` or `>` the block ran and then came `parse error:
empty command`). What works: `hamsh -c 'for i in range(200) { cp a b ; rm
b }' &` (a new shell: this one's variables are not in it), `x = $(cmd)` in
the loop, a redirection on each command (`echo $i >> /tmp/log`).

## 6. Namespaces

Unchanged in both block forms (docs/namespaces.md):

```
ns { bind -b /tmp/mybin /bin ; ls /bin }
ns clean { bind '#r' /bin ; ls / }
box = ns clean { bind '#r' /bin }      # a template is a value
enter box { ls / }
p = spawn box { sleep 5 }              # a process is a value: wait $p, kill $p
with bind('/tmp/a', '/mnt') as m { ls /mnt }
ns clean:
    bind '#r' /bin
    ls /
```

`mounts()`, `binds()` and `errstr()` are the shell's. The bodies of `ns`,
`enter`, `spawn` and `with bind/mount/enter` blocks run in the shell's
runtime (its reading of a body predates the language: a namespace body is
a list of commands and simple assignments); `$x` in them is the language's
variable.

## 7. Scripts and the prompt

* `hamsh FILE [ARGS]` runs any script (the name's ending does not matter)
  and ends with its status; `sys.argv` is `[FILE, ARGS...]`. The start-up
  files `/etc/rc.*` leave a prompt behind. `source FILE` runs a script in
  this shell; `hamsh -c TEXT` runs TEXT.
* `hamsh` alone starts a nested shell: a prompt and nothing else, the
  parent's environment (`SHLVL` one higher), a copy of its namespace;
  `exit N` or Ctrl-D on an empty line ends it with the status (handbook,
  section 8.6a). The first shell of an ssh or cpu session ends the same
  way, and shows no banner; the console's and flick's terminal's ignore
  Ctrl-D.
* An uncaught exception prints a traceback (file, line, function) and the
  status is 1.
* **Ctrl-C** interrupts what runs: a program, or the language itself (a
  loop at the prompt or in a script) with `KeyboardInterrupt`; a loop
  whose command Ctrl-C ended stops too.

## 8. What changed from the shell's language before 2026-12-04

The language is Python's now, so `lang.ses` and `shell.ses` record these on
purpose (`tests/shell/diff/intended/`): `True`/`False`/`None` print as
Python prints them; `17 / 5` is `3.4`, floats print as Python prints them;
errors are tracebacks; `upper(s)` and `lower(s)` are gone (`s.upper()`);
`x = "a $n"` is a plain string (`$` is a command line's); `$( )` is
command capture; a function is called as `f(x)`, not `f x` (except as a
stage of a pipeline, since 2026-12-16: 4b); `V=local`
alone is the Python assignment of the variable `local` (so: an error), use
`V = "local"`; recursion is limited by memory, not to 12 levels; `hamsh
FILE` prints no start-up banner.

## 9. The engine

### What it runs

The Python language as MicroPython programs use it: int, bool, float, str
(UTF-8), bytes, bytearray, list, tuple, dict, set, frozenset, range, slice;
functions with defaults, `*args`, `**kwargs`, keyword-only arguments;
closures, `global`, `nonlocal`, `lambda`; classes (C3 order), `super()`,
special methods, `@property`, `@staticmethod`, `@classmethod`; exceptions;
generators, `yield from` (with `send`, `throw` and `close` passed on to
the iterator it waits for), comprehensions; `with`; f-strings, `%`,
`str.format`; `*` unpacking; `:=`; `import` of modules from files;
`async def` and `await` (a coroutine is a generator, `await` is `yield
from`; `async with` and `async for` are refused by name). `open()` gives
file objects (below); `bytes` and `bytearray` have str's methods (`find`, `split`,
`strip`, `partition`, `center` ...: one implementation for both).

Modules in the engine: `sys`, `math`, `time`/`utime`, `gc`, `micropython`,
`os`/`uos`, `struct`/`ustruct`.

**`os.environ`, `os.getenv`, `os.putenv`, `os.unsetenv`** are the shell's
own environment (since 2026-12-11; `os.getenv` answered `None` for every
name before): the exported variables, what `export NAME=value` sets, `env`
lists and a command started afterwards is handed. `os.environ["V"] = "x"`
is `export V=x` (and `$V` in a command line is `x`); `del os.environ["V"]`
and `os.unsetenv("V")` are `unset V`; `"V" in os.environ`, iteration,
`keys`, `values`, `items`, `get`, `pop`, `setdefault`, `update`, `copy`
and `len` work on it. A variable of the language (`x = 5`) is not in the
environment and is not handed on, as section 4 and the handbook (8.6a)
say; names and values are str. The shell's limits are the environment's:
32 variables (`OSError` 12 beyond), a name of 31 bytes and a value of 191
(`ValueError`: nothing is cut short). `os.putenv` and `os.environ` are one
table here (in CPython `putenv` does not change `os.environ`). Modules written in Python and kept in
flash as their text (`lib/py/frozen/*.py`, made into `lib/py/frozen.ad` by
`scripts/pyfrozen.py`; compiled when first imported; `NAME` is also
`uNAME`), since 2026-12-08:

| module | |
|--|--|
| `machine` | Pin, Signal, I2C, SPI, UART, PWM, ADC over the device files of `docs/devices.md` |
| `json` | `dumps` (with `separators`, `indent`), `dump`, `loads`, `load` |
| `re` | a backtracking matcher: `compile match search fullmatch sub subn split findall finditer escape`; classes, groups, named groups, lazy and counted repeats, `\|`, `\d \w \s \b`, flags `I M S`; match objects with `group groups groupdict start end span`. Patterns and subjects are str |
| `asyncio` | `run create_task sleep sleep_ms gather wait_for wait_for_ms Event Lock`, tasks with `cancel`, `get_event_loop`; the processor sleeps while every task waits |
| `binascii` | `hexlify unhexlify b2a_base64 a2b_base64 crc32` |
| `collections` | `namedtuple deque defaultdict Counter`; `OrderedDict` is `dict` (which keeps its order) |
| `io` | `StringIO`, `BytesIO` |
| `errno`, `random` | the error numbers; `seed getrandbits randrange randint random uniform choice shuffle` |

An `OSError` from the system carries its number (`e.errno`, `e.args[0]`)
and the C library's text for it: `open()` and the `os` functions raise what
the kernel answered (`[Errno 2] No such file or directory: PATH`, `[Errno
21] Is a directory`, `[Errno 30] Read-only file system`, `[Errno 24] Too
many open files` ...), since 2026-12-09; before, every failed `open` for
reading said errno 2.
`print(..., file=f)` writes through `f.write` for any object.

**Standard input** (since 2026-12-16, emulator only): `input()` and
`sys.stdin` take a line of any length up to 65536 bytes. A longer line is
read to its end and refused, `ValueError: line longer than 65536 bytes
(read and dropped)`; the next read starts at the line after it. Before,
`input()` gave at most 255 bytes, so a longer line came back as several
lines. `sys.stdin` has CPython's `read([n])`, `readline()` (with its
newline, `""` at the end), `readlines()`, `fileno()` and iteration (`for
line in sys.stdin:`). A line is read a byte at a time, as `input()` reads
it, so a pipeline's next reader (`read`, a command) gets the rest; on the
console a carriage return is a newline. `read()` takes what is there, in
256-byte pieces, unchanged. `sys.stdout.read()` raises `OSError: not
readable`.

**`open(DIR)` opens a directory for reading**, as Plan 9 reads a
directory as a file (CPython refuses with `IsADirectoryError`): `read()`
gives the names in it, a line each, in the directory's own order, which
`ls -U` shows (`ls` sorts since 2026-12-15) (a union
directory: every member's names, each once); `readline()`, `readlines()`
and iteration give a name at a time; `os.listdir` reads the same text.
Opening a directory for writing or appending raises `OSError` 21 (`Is a
directory`). Decided as documented behaviour on 2026-12-11; nothing was
changed for it.

**A file object nobody holds is closed** (since 2026-12-09), as
MicroPython closes it: at a collection, not at once as CPython does. A
process has 16 descriptors, so the engine does not wait for the heap to
fill: it collects when four files have been opened and not closed since
the last collection, before a command runs while file objects are open
(the command needs descriptors of its own), and when the system refuses a
descriptor or says a file is busy (`open`, `os.listdir`, `os.stat`,
`os.remove`, `os.rename` are then tried once more). So `open(F).read()` in
a loop runs for any number of turns, a generator left in the middle of a
file and a `with` block left by an exception hold nothing, and a file that
was read that way can be removed. `/proc/self/fd` lists a process's open
descriptors. Not in a `ns { }` block: its child borrows the shell's heap
and collects nothing; close files there with `with` or `close()`.
A descriptor belongs to the process that opened it (since 2026-12-11): a
file opened in a `ns { }` block and left open is a closed file once the
block has ended (`ValueError: I/O operation on closed file`), its
descriptor gone with the block's process, and the shell closes nothing of
its own for it (before, the shell's next collection closed whatever had
that number in the shell). A file the shell opened before the block and
closed inside it is still the shell's open file afterwards.

**Integers are 64-bit**: a result outside -2^63 .. 2^63-1 raises
`OverflowError`, never wraps. MicroPython's are unbounded; that is the one
deliberate difference. (Since 2026-12-24 also where a float becomes an
int, `round(1e300)`, `math.floor`, `"%d" % 1e30`, and for a `range` of
2^63 items or more; `1e300 // 1` is `1e300`. Those wrapped.)

**Floats** (since 2026-12-24): a float's text is read as the nearest
float64, so `float(repr(x)) == x` for every x and a constant typed with
more digits than a float holds (`3.14159265358979323846`) is the right
one; `"%.0f" % 0.6` is `1`; `"{:,.2f}"` puts the group marks in;
`math.sqrt` and `x ** 0.5` are the nearest float; `math.log10` of a power
of ten is whole.

**The math library** (since 2026-12-24): `exp`, `log`, `sin`, `cos`, `tan`,
`atan`, `atan2` and `pow` (also `**` on floats) are FreeBSD's msun, Sun's
fdlibm, written again in Adder (`lib/py/fdlibm.ad`; where it came from and
how it was checked: [`PROVENANCE.md`](PROVENANCE.md)). Their answers are
that library's bit for bit, an error below one unit in the last place.
CPython's are the PC's C library's, which is right to the last bit more
often: the two differ in the last digit for about 10 in 100 arguments of
`exp` and `pow`, 3 in 100 of `sin`, `cos` and `tan`, fewer for `log` and
`atan` (measured). So `math.exp(1)` is `2.7182818284590455`, one unit
above `math.e`. `asin` and `acos` are made from `atan2` and `sqrt`, the
hyperbolic functions and `expm1` from `exp`: a unit or two. Where CPython
raises `OverflowError` or `ValueError` for a result outside the floats
(`math.exp(1000)`, `2.0 ** 2000`, `math.sin(inf)`), hamsh gives `inf` or
`nan`, as MicroPython does.

**Depth** (since 2026-12-24): what is nested deeper than the shell's
native stack allows is refused, not run off the stack: `SyntaxError:
nested too deeply` for source and `RecursionError` for comparing or
hashing lists and tuples nested thousands deep. How deep source may be
follows the stack that is left, not a count: 150 brackets, braces or
nested calls work on the Teensy's 32 KB (measured in its memory in the
emulator) and on the QEMU boards' 64 KB, 200 are refused (CPython's own
limit is 200 parentheses); a sum may have 400 terms. `json.loads` reads
deeper documents (it is written in the language). Calls of Python
functions do not use the native stack and are limited by memory.

**Memory** (since 2026-12-24): the collector runs in time also when more
than half of all the engine can have is live (the shell tells it the
limit), a `MemoryError` collects before its handler runs, and an uncaught
one prints its traceback. An allocation that finds no memory while the
heap holds garbage is tried once more after a collection when the
instruction is one that had changed nothing yet: an operator or a
subscript on built-in values (`a + b`, `s * n`, `l[a:b]`), building a
list, tuple, dict or string, and `bytearray(n)`, `bytes(x)`, `list(x)` and
the other built-in types called with plain values. Not: method calls
(`"".join(parts)`, `f.read()`), anything with an instance, an iterator or
a generator; for those, `gc.collect()` after dropping something large. A
list made shorter (`del l[a:]`, `pop`, `clear`) lets go of what it
dropped; `buf += data` and `l *= n` change the object itself. On the QEMU
boards the engine can have 7 MB, not the 8 its limit says: its segment
needs one MPU region, and of the 8 MB window the program arena has 7. **Ctrl-C** in
`time.sleep()` and `input()` is `KeyboardInterrupt` (it was nothing, and
`EOFError`).

### Compatibility

`tests/pycompat`: 61 scripts written the way MicroPython programs are and
410 of MicroPython's `tests/basics` (MIT, `basics/PROVENANCE`), against
CPython's output. On the PC build (`make test` part 13): **401 of 471**
since 2026-12-24 (fifteen scripts added that day, one for each fault found
in two rounds of review: the ends of 64 bits in ranges and slices, float
rounding and float to int, float texts read exactly, `math.sqrt` and
`log10`, a full heap, deep nesting, group marks in a float, in-place
operators, lists made shorter, `bytearray(n)`, an allocation done again,
the math library, the math module's table; 386 of 456 since 2026-12-15,
383 of 455 on 2026-12-08, 350 of 451 before that: the
scripts all pass; of the basics, 340 of 410). The shell's language before 2026-12-04 passed 1 of
450. `tests/pycompat/ondev` runs the modules written in Python on the
board, in the emulator (`make test`) and in the Teensy's memory
(`make test-teensy`).

What still fails (70 of the basics), counted by cause on 2026-12-15: 21
are error cases that MicroPython or CPython report and hamsh lets pass (a
wrong keyword or a wrong count of arguments to a built-in, `**` with a
duplicate key, a positional-only parameter given by name, `del` of a
cell); 10 skip themselves for a feature left out (descriptors and
`__set_name__`, `__delattr__` / `__setattr__` hooks, code objects,
`memoryview`, `int` with a base prefix in odd forms, `slice.indices`,
`generator.pend_throw`); 16 end in an error of their own, each a
different one (the walrus in a comprehension's enclosing scope,
`pow(a, b, None)`, a subclass of `str`, `int` or `tuple` given to
`bytes`, `bytearray` or `+`, `iter(x).__next__`, a `staticmethod` of an
operator, a call with a starred argument after a keyword, `continue` in a
`finally`, `StopIteration` raised inside `yield from`); 23 print another
value (`range` and `super` reprs, `dir()` and `__dict__` of a class,
bound-method identity, `bytes % x` and `\u` in bytes, the arguments of
`throw()`, a CR in source text, `%` formatting corners, the nested
f-string of Python 3.12, `~True`). No cause is shared by more than three
tests, so there was no cheap fix for many at once; two were cheap and
are fixed (`set.difference_update()` and `intersection_update()` with no
or several arguments). By kind, as before: features left out on
purpose (below); `memoryview`; classes that inherit from `dict`, `list`,
`tuple` or `str`; descriptors and `__set_name__`, `__delattr__` /
`__setattr__` hooks; code objects (`fun.__code__`); the walrus inside a
comprehension binding in the enclosing scope; error cases that MicroPython
or CPython report and hamsh lets pass (a wrong keyword argument to a
built-in, `**` with a duplicate key); `%` formatting with a dict in odd
places; f-strings nested with the same quote (Python 3.12).

**Left out because the shell would change** (the line dispatch of section
1 stays as it is; David, 2026-12-08: "as long as we don't take it too far
by breaking the shell use"):

* a line that is a bare tuple of names, `enumerate, exec` (MicroPython's
  tests use it to ask whether a name exists): a name followed by words is
  a command line, here the command `enumerate,`. Write `(enumerate, exec)`.
* a line that starts with `{` (a dict or set display as a statement,
  `{print(1): print(2)}`): `{` starts a block. Write `({ ... })` or assign it.

### Speed

Millions of instructions counted by QEMU (`-icount shift=0`, mps2-an500)
against MicroPython's QEMU port (commit cb9c46b, MPS2_AN500), start-up
subtracted (`tests/pycompat/bench`):

| benchmark | engine 2026-12-04 | engine 2026-12-05 | MicroPython | ratio now |
|--|--:|--:|--:|--:|
| b1_loop | 158 | 60 | 76.9 | 0.8 |
| b2_arith | 181 | 61 | 89.2 | 0.7 |
| b3_strbuild | 118 | 68 | 168.9 | 0.4 |
| b4_dict | 129 | 91 | 317.5 | 0.3 |
| b5_calls | 74 | 33 | 43.9 | 0.8 |
| b6_list | 19 | 5 | 6.5 | 0.8 |
| b7_pystone | 94 | 48 | 105.4 | 0.5 |
| b8_classes | 80 | 24 | 30.8 | 0.8 |

(QEMU's counts are of instructions. On the Teensy hamsh took 1.7 to 2.8
cycles an instruction against MicroPython's 1.3 to 1.6 on 2026-12-05:
hamsh runs in place from the QSPI flash through the 32 KB instruction
cache, MicroPython keeps its interpreter in ITCM. The board's numbers:
`tests/pycompat/bench/teensy/README.md`.)

The target (David, 2026-12-04, 2026-12-05) is MicroPython's time or less on each, measured on the Teensy.

2026-12-08 (the modules, `async`/`await`, bytes methods, formatting): the
eight counts are unchanged within one million instructions (57 58 67 90 32
5 46 22 against 57 58 68 91 34 5 46 22 for the tree before, same compiler);
the shell's code on the Teensy grew from 417,678 to 455,394 bytes (+37.7 KB), of which
about 33 KB is the text of the modules written in Python.

### How it works

| file | |
|--|--|
| `lib/py/obj.ad` | values, the heap, the collector, the primitive types |
| `lib/py/lex.ad`, `parse.ad` | the tokenizer and the parser (with the line dispatch and command lines) |
| `lib/py/comp.ad`, `code.ad` | scopes, the compiler, the opcodes |
| `lib/py/vm.ad` | frames, calls, the dispatch loop, exceptions, generators |
| `lib/py/ops.ad`, `bi.ad`, `bi2.ad`, `bi3.ad` | operators, the built-in functions and methods |
| `lib/py/cmd.ad` | commands as values: command results, values in a command line, the runtime's values |
| `lib/py/mod.ad`, `io.ad`, `pstruct.ad`, `frozen.ad` | import and the modules |
| `lib/py/shell.ad` | what hamsh uses of the engine |

* Values are 32 bits (a small integer, or an offset into the heap); the
  heap is one region that may move; the collector marks and slides (only at
  safe points: a loop's jump back, a call, between two lines at the
  prompt).
* A line is compiled to bytecode and run; calls do not recurse in native
  code.
* The dispatch loop (`_run` in `lib/py/vm.ad`) keeps the current frame's
  state in 32-bit locals (Adder computes on 64-bit words; every address is
  cut to 32 bits, so the loop is 32-bit code on the Cortex-M): the frequent
  instructions (locals, constants, small-int arithmetic and comparisons, a
  comparison followed by its jump as one step, jumps, `for` over a range
  or a list, global names, an instance's attributes and methods, calls of
  Python functions with their exact positional arguments, returns) run
  there and call nothing; every other instruction goes through the slow
  path (`_run_slow`, `_op_other`), after which the locals are read again
  (anything may allocate, and then the heap may move or be compacted).
* `LOAD_GLOBAL` and `STORE_GLOBAL` carry a hint where their name was found
  (the entry in the module's dict, or in the builtins' dict with the
  module dict's version, a number that changes whenever a key is added or
  removed); `LOAD_ATTR`, `STORE_ATTR` and `LOAD_METHOD` the entry in an
  instance's dict or its class's. A hint is believed only where the slow
  path would find the same (the entry still holds the name; no property,
  no `__setattr__`; for a method, an instance dict that surely lacks the
  name), so a wrong or stale hint costs a lookup, never a wrong answer
  (`tests/pycompat/scripts/p41_fastpaths.py`).
* A list of small ints is sorted in place (heapsort; equal small ints
  cannot be told apart); others by a stable merge sort.
* The shell's hottest functions are first and together in its file
  (`user/hamnix/hamsh.order`), for the instruction cache when it runs in
  place from flash.
* A command line is handed to the shell's runtime (`pyport_cmd` in
  `user/hamnix/hamsh.ad`); a value in it travels as a shell variable
  `_hN`; a capture goes through a file in `/tmp`. A namespace template is a value of the language (its block as a
  function); `spawn` gives the pid.
* The engine's memory is the last group of the shell's heap
  (`SH_PY_STACK`, `SH_PY_HEAP`, `SH_PY_LIMIT` in `boards/*/shell.ad`)
  while the shell's block can grow for it. When it cannot (on the Teensy
  the block is in on-chip RAM, and a second shell running a script has
  what the first leaves), the engine's region moves to the process's
  second segment (`hmicro_seg`, handbook 5.3a), up to `SH_PY_SEG` bytes
  (16 MB on the Teensy): in on-chip RAM while it is at most 256 KB and
  there is room (since 2026-12-07; before, always PSRAM), then in PSRAM;
  it comes back into the block between two lines at the prompt when it
  fits there again. The engine keeps offsets,
  not addresses, so a move is one copy.

### The Feather

David, 2026-12-04: the language must run on the Feather too, with one
implementation everywhere. Since 2026-12-05 the shell's own evaluator is
gone from `user/hamnix/hamsh.ad`: the language is the engine's, and the
shell keeps a command-line runner (pipelines, `&&` and `||`, `&`,
redirections, here-documents, globs, the built-ins). Until the engine fits
the Feather's flash, that board builds the shell as it was before
(`user/hamnix/hamsh_feather.ad`, put in place by `BOARD_SWAPS` with
`lib/py/shell_none.ad`).

### Testing

* `tests/pycompat/host.sh` builds the engine for the PC;
  `tests/pycompat/hostrun.py build/pyhost/pyhost` runs the corpus;
  `pyhost` with no file runs standard input line by line as the prompt
  does (`PYHOST_SHELL=1`: names may be the PC's commands, `/bin/sh`
  standing in for the runtime).
* `tests/pycompat/mpy_run.py FIRMWARE [--compare] FILE...` runs files on
  MicroPython's QEMU port.
* `tests/pycompat/bench.py [--elf ELF] [--mpy FIRMWARE]` times the
  benchmarks (`tests/pycompat/bench`) on the QEMU board with `-icount`
  (millions of instructions), against MicroPython's QEMU port when given
  its firmware; `tests/pycompat/qemush.py` is the emulator driver it uses.
  The real Teensy's numbers: `tests/pycompat/bench/teensy/README.md`.
* `tests/shell/diff/hamsh.ses`: the language at the prompt on the QEMU
  board (`run.sh check`).
