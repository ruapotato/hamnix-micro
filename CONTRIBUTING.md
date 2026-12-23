<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Contributing

Contributions are welcome: fixes, tests, documentation, drivers, new boards.
The way in is a fork and a pull request.

1. Fork [ruapotato/hamnix-micro](https://github.com/ruapotato/hamnix-micro)
   on GitHub and clone your fork.
2. Make a branch from `main` for one change:
   `git switch -c fix-the-thing`.
3. Make the change, with a test that fails without it where that is possible.
4. Run the tests (below), push the branch to your fork and open a pull
   request against `main`.

[Pull request #1](https://github.com/ruapotato/hamnix-micro/pull/1) is a good
one to copy: one bug, what went wrong and why, the fix, a kernel test that
fails without it, and what was tested and what was not.

For something large (a new program, a new subsystem, third-party code), open
an issue first, so that we agree on the shape before you do the work. Several
small pull requests are easier to take than one large one.

## AI-written code is welcome

Much of Hamnix Micro is written with an AI's help, and yours can be too. It
is held to the same standard as any other code: you have read it, you can
say what it does, and you have run it. Say in the commit or the pull request
that an AI helped (a `Co-Authored-By:` line is enough), and don't report a
test as passed unless it ran.

## Tests

The README's [quick start](README.md#quick-start-qemu) lists what the build
needs, the Adder compiler among it. No board is needed for any of these:

```sh
make test ADDER=/path/to/adder          # QEMU, Cortex-M7
make test-m4 ADDER=/path/to/adder       # QEMU, Cortex-M4F
make test-m33 ADDER=/path/to/adder      # QEMU, Cortex-M33
make test-teensy ADDER=/path/to/adder   # the Teensy's checks, without a Teensy
```

If something fails that your change did not cause, or you could not run one
of them, say so in the pull request; that does not rule it out. Say too
whether it ran on a real board or in the emulator only.

## Code

- Follow the code around it. The kernel and most programs are in
  [Adder](https://github.com/ruapotato/adder/tree/cortex-m7).
- Memory is scarce: say what a change costs in flash and RAM if it is more
  than a little.
- When behaviour changes, change its page in `docs/` in the same commit.
- A bug in the Adder compiler is fixed in the compiler, not worked around
  here.
- Third-party code goes in `third_party/`, unmodified, with its licence file
  and an `UPSTREAM` file that says where it came from. Its licence has to be
  compatible with the AGPL.

## Credit and licence

Your commits keep your name, and you are added to the README's
[contributors](README.md#contributors). In a new file, put your own name on
the copyright line, not David Hamner's. Contributions are under the
project's licence, AGPL-3.0-or-later.
