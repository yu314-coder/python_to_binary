# python-to-binary

`py2bin` turns Python, C and C++ programs into native executables for macOS,
Windows and Linux. It is written in Python and uses only the standard library:
there is no `gcc`, `clang`, assembler, linker or SDK behind it. Any machine
with Python 3.10 or newer can build for all six targets.

```sh
pip install python-to-binary

py2bin compile-capi app.py -o app      # Python, compiled to machine code
py2bin cc main.cpp -o app              # C or C++
py2bin make                            # answer three questions instead
```

<p align="center">
  <img src="docs/file-kinds.svg" alt="What py2bin does with each kind of file: Python, C and C++ source are translated to C and compiled to machine code by py2bin's own compiler; headers are pasted in where an include names them; packages, html, css, js and other files are carried into the bundle unchanged." width="900">
</p>

**Contents:** [Which command to use](#which-command-to-use) ·
[Targets](#targets) · [Python](#python) · [C and C++](#c-and-c) ·
[Mixed projects](#mixed-projects) · [Shipping an application](#shipping-an-application) ·
[Speed](#speed) · [Known limits](#known-limits) ·
[Troubleshooting](#troubleshooting) · [How it works](#how-it-works)

## Which command to use

| you have | command | what you get |
|---|---|---|
| a Python program that must simply work | `freeze` | your program beside a real interpreter, in one file. Every package works; it runs at Python's speed |
| a Python program to compile | `compile-capi` | machine code that calls CPython for its objects. No source inside; faster on numeric code |
| a small Python program that needs no packages | `compile` | machine code with no Python at all, about 30 KB. Accepts a small subset of the language |
| C or C++ | `cc` | an executable that needs nothing installed |

A `compile-capi` executable uses the CPython on the machine it runs on. To
carry one inside, see [Shipping an application](#shipping-an-application).

> **Integers in `compile` wrap at 64 bits.** `v = v * 2` repeated seventy
> times answers 0 there. `freeze` and `compile-capi` have Python's unbounded
> integers.

Three ways to be asked instead of typing options:

```sh
py2bin make                 # installed with pip
python3 build.py            # from a clone, with nothing installed
python3 get-py2bin.py       # from that one file: it fetches py2bin first
```

They ask which file is the program, which machine it is for and, for Python,
how to build it. There is also an [npm wrapper](npm/README.md) for Node
projects. `py2bin --help` lists every command, and `py2bin COMMAND --help` its
options.

## Targets

| | x86-64 | arm64 |
|---|---|---|
| **macOS** | `darwin-x86_64` | `darwin-arm64` |
| **Windows** | `windows-x86_64` | `windows-arm64` |
| **Linux** | `linux-x86_64` | `linux-arm64` |

Name one with `--target`; without it, the build is for the machine you are on.
All six have been run on a processor of their own architecture.
`darwin-universal2` writes one file that runs on both Intel and Apple silicon.

`freeze` for another system needs a CPython built for that system.
`--auto-fetch` downloads one where it is published; otherwise make a pack on
such a machine with `py2bin runtime-pack` and pass it with `--runtime-pack`.

iOS is not a target, though py2bin can run inside an iPad Python app and build
for the other systems from there.

## Python

`compile-capi` compiles your program and the modules of your own project.
Installed packages are not translated; they are imported as usual, so NumPy,
Pillow or pywebview keep working.

Nearly all of the language is supported: classes and metaclasses, closures,
decorators, generators, `async`, `match`, `with`, exception groups,
comprehensions, dataclasses, enums, typing, packages and relative imports.
Results, exceptions and evaluation order are meant to be exactly CPython's. A
construct that is not supported is refused with its file, line and column.

What differs from running under CPython:

- compiled functions make no frames of their own: `sys._getframe()` answers
  the module's frame, debuggers cannot step in, and a traceback shows the
  error without your source lines;
- `locals()` inside a generator or an `async def` is refused;
- replacing `builtins.len` or `builtins.str` while the program runs has no
  effect on compiled code.

## C and C++

```sh
py2bin cc main.c util.c -I include -o app
py2bin cc main.cpp shapes.cpp --target windows-x86_64 -o app.exe
```

Name every source file: there is no linker, so they are compiled together as
one program. `python3 build.py main.cpp` finds the other files beside it for
you.

| option | meaning |
|---|---|
| `-I DIR` | another directory to search for headers |
| `-D NAME[=VALUE]` | define a macro |
| `-l NAME` | a shared library whose functions the program calls |
| `--onefile` | fold carried libraries into the executable |

**Headers.** py2bin ships its own C and C++ standard headers and never reads
the system's, so a build gives the same result on any machine. Your own
headers are used first. For Windows it also has its own `<windows.h>`, with
the types, windowing, files and COM calls programs commonly use. A third-party
header can be downloaded with `py2bin fetch-header nlohmann/json.hpp`, or
during a build with `build.py --auto-fetch`.

**C++** is translated to C and then compiled. That covers:

- classes, multiple inheritance, virtual functions, `dynamic_cast`;
- templates, overloading, operators, lambdas, `auto`;
- copies, moves and destructors, exceptions, references, namespaces;
- the standard library: strings, containers, smart pointers, `std::function`,
  `optional`, `variant`, `tuple`, algorithms, streams, files, `filesystem`,
  `chrono`, `random`, threads, mutexes and atomics.

What cannot be translated yet is refused by name. The main gaps are under
[Known limits](#known-limits).

## Mixed projects

Python, C or C++, and web files can go into one application:

```sh
py2bin compile-capi app.py --native native --include web \
       --app --name App --onefile --embed-python -o App.app
```

| in the project | becomes |
|---|---|
| `app.py` and your own modules | machine code |
| `native/` (C or C++ with a `main`) | a helper program for the same target, which the Python starts with `subprocess` |
| `web/` (HTML, CSS, JavaScript, anything else) | the same files, unchanged |
| imported packages | carried inside the bundle |

`--find-assets` reads the program for the files it opens and carries those too.
`build.py` and `make` do this without being asked.

## Shipping an application

**macOS**: an `.app` with its own interpreter, and a compressed disk image:

```sh
py2bin compile-capi app.py --target darwin-universal2 \
       --app --name "My App" --icon icon.icns --embed-python --dmg \
       -o "My App.app"
```

Bundles are signed ad hoc, not notarised. An app downloaded through a browser
must be allowed once under **System Settings → Privacy & Security → Open
Anyway**.

**Windows**: an executable with Python and packages beside it:

```sh
py2bin compile-capi app.py --target windows-x86_64 \
       --auto-fetch --fetch-package psutil --icon app.ico --crash-log \
       -o dist/MyApp.exe
```

**One file, any package**: the simplest way to hand a program to someone:

```sh
py2bin freeze app.py --compact -o app      # app.bin, or app.exe for Windows
```

| option | meaning |
|---|---|
| `--embed-python` | carry the interpreter inside the macOS `.app` |
| `--bundle-site DIR` | carry the packages from this `site-packages` |
| `--include PATH` | carry a file or directory the program opens |
| `--prune-unused` | leave out modules the program cannot import |
| `--keep-module NAME` | keep one that is only imported by a computed name |
| `--exclude NAME` | leave a module out |
| `--zip-stdlib` | compress the carried standard library |
| `--onefile` | pack the macOS bundle into its own executable |
| `--crash-log` | write `crash.txt` if the program dies |
| `--publisher`, `--product`, `--app-version`, ... | what the program says of itself |

Nothing is downloaded unless you ask with an option such as `--auto-fetch`.
Downloads are checked against their published SHA-256, and `--fetch-lock FILE`
records the hashes so that later builds must match.

A one-file program unpacks itself when it starts, using `sh` and `tar` on
macOS and Linux and PowerShell on Windows.

## Speed

Milliseconds for a whole run, start-up included, best of nine on an Apple M4.
Each row is the same program written in Python, C and C++.

| workload | CPython | `freeze` | `compile-capi` | `cc` (C) | `cc` (C++) | `clang -O0` | `clang -O2` |
|---|---|---|---|---|---|---|---|
| print one line | 16.6 | 22.6 | 12.8 | 2.2 | 1.8 | 2.0 | 1.9 |
| integer loop | 879.5 | 891.6 | 109.8 | 78.7 | 78.3 | 78.0 | 62.2 |
| function calls | 152.7 | 159.1 | 33.3 | 10.7 | 10.6 | 11.1 | 6.6 |
| float loop | 451.6 | 467.2 | 37.4 | 15.8 | 16.3 | 20.1 | 9.3 |
| sieve over an array | 474.8 | 478.1 | 394.5 | 16.4 | 26.4 | 20.8 | 12.7 |
| a million string appends | 78.3 | 88.3 | 54.7 | 7.5 | 40.3 | 31.0 | 30.1 |
| a map filled and read | 153.8 | 162.4 | 107.3 | - | 127.7 | - | - |

`compile-capi` gains most on arithmetic, loops and calls between your own
functions. Method calls, attribute access and creating objects can be slower
than in CPython. Put hot loops inside a function: variables at module level
are not kept in registers.

Building C is quick. C++ takes longer because it is translated first: about ten
seconds for a hello-world, and up to a minute for a short program that uses
several library headers.

## Known limits

**C and C++**

- No linker, so object files and static libraries cannot be used.
- `pthread_create` is refused on Windows targets; `std::thread` works there.
- C++ not accepted yet: `alignas`, `std::variant` with four or more types,
  `std::mt19937_64`, static member templates, generic lambdas that take a
  pack, a `unique_ptr` with a function pointer as its deleter, an anonymous
  union with a member that has a constructor, `c ? &derived : &base`, and
  `std::ref` anywhere but in the arguments of a `std::thread`.
- `std::atomic<T>` always takes eight bytes, so `sizeof` differs from other
  compilers.
- A parameter passed by value is destroyed when the function returns. The
  standard allows this, but clang waits for the end of the expression.

**Packaging**

- A universal macOS `.app` cannot also be packed with `--onefile`.
- A compiled Linux program uses the Python installed on that machine; use
  `freeze` on Linux to carry one.
- Linux executables have no icon; set one in a `.desktop` file.

## Troubleshooting

| what you see | what to do |
|---|---|
| `ModuleNotFoundError` in a built program | carry the package with `--bundle-site` or `--fetch-package`; if it is imported by a computed name, add `--keep-module NAME` |
| no wheel for the target | pass another with `freeze --wheel-dir`, or leave the package out with `--exclude` |
| `libpython3.x` not found | install that Python on the machine, use `--embed-python` on macOS, or use `freeze` |
| a windowed program closes at once | build with `--crash-log` and read `crash.txt` |
| a header is not found | add `-I DIR`, or fetch it with `py2bin fetch-header` |
| a macOS app stops opening after you edit it | rebuild it: changing a file breaks the signature |
| a pywebview window does not open on Linux | carry a Qt backend: `--fetch-package PySide6-Essentials --fetch-package PySide6-Addons` |

If a program builds but answers differently from CPython or clang, that is a
bug: please [open an issue](https://github.com/yu314-coder/python_to_binary/issues)
with the smallest program that shows it.

## How it works

```
Python ── capi_emit ─────┐
C++ ───── cpp_frontend ──┤
                         ▼
C ── c_preprocessor ── c_frontend ── native/ir ── optimizer
                                                     │
                  Mach-O · PE · ELF ◄── arm64 · x86_64
```

Every stage is a Python module under [`src/py2bin/`](src/py2bin). The C library
functions a program uses are C source that py2bin compiles along with it.
"Pure Python" describes py2bin itself: packages you bundle, such as NumPy,
bring their own native code.

More detail:

- [Architecture](ARCHITECTURE.md)
- [Detailed guide](docs/DETAILED_GUIDE.md)
- [The tier with no Python](docs/NATIVE_AOT_ARCHITECTURE.md) and
  [calling native libraries from it](docs/NATIVE_EXTERN_ABI.md)
- [Examples](examples)

## Status

The version is 0.10.1. Its latest check passed 2,888 tests, and the output of
1,870 C and C++ programs matched clang's on macOS arm64. One more prints how
far apart two heap blocks are, which is the allocator's own choice, and nine
have no reference answer. All of them were built for all six targets; the only
refusals were the two that call `pthread_create`, on Windows. All 152 Python
programs compared matched CPython.

Earlier release notes are in the
[previous README](https://github.com/yu314-coder/python_to_binary/blob/d8ae4f669ce58fb4deb5d109fb44e0e6a2f35227/README.md#release-notes).

## License

[MIT](LICENSE)
