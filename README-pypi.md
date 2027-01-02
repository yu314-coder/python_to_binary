# python-to-binary

`py2bin` turns Python, C and C++ programs into native executables for macOS,
Windows and Linux. It uses only the Python standard library: no `gcc`,
`clang`, assembler, linker or SDK. Any machine with Python 3.10 or newer can
build for all six targets.

```sh
pip install python-to-binary

py2bin compile-capi app.py -o app      # Python, compiled to machine code
py2bin cc main.cpp -o app              # C or C++
py2bin freeze app.py --compact -o app  # Python shipped with its interpreter
py2bin make                            # answer three questions instead
```

What goes in, what each kind of file passes through, and what comes out:

![What py2bin does with each kind of file: Python, C and C++ source are translated to C and compiled to machine code by py2bin's own compiler; headers are read where an include names them; packages, web files and other data are carried into the bundle unchanged.](https://raw.githubusercontent.com/yu314-coder/python_to_binary/v0.10.2/docs/file-kinds.svg)

## New in 0.10

- **Fixed in 0.10.2.** 0.10.1 could build C++ that printed wrong values or read
  freed memory: a method returning something held by one of its own locals
  (`return it->second;`), a structure with a destructor and no copy constructor
  (destroyed twice), a class built from a `{1, 2}` list (wrong constructor, or
  its elements never destroyed), members left out of `Cache c{2};` (never
  built), an `enum` with a stated type (wrong size), and a narrow bit-field in
  arithmetic, in C as well. If you built C or C++ with an
  earlier 0.10 release, rebuild with 0.10.2.
- **C++.** `py2bin cc main.cpp` builds C++ with no C++ compiler installed:
  classes and multiple inheritance, templates, lambdas, exceptions, copies and
  moves, and py2bin's own standard library, with strings, containers, smart
  pointers, streams, files and threads.
- **More of C.** Programs in several files, variadic functions, bit-fields,
  more standard headers, and shared libraries with `--library NAME`
  or `--library NAME:f,g`.
- **Faster compiled Python.** Loops with integer or float arithmetic, and calls
  between your own functions, run about 3 to 5 times as fast as in 0.9.13.
- **Python, C and web files in one application.** `--native` compiles C or C++
  beside your Python, and `--find-assets` carries the files a program opens.
- **Compiled functions are real functions.** `type(f).__name__` is `function`,
  and libraries that inspect functions see what they expect.
- **Windows fixes.** A C program could be given bad memory by its first
  allocation, and several values were cut to four bytes.
- **Your name on the program.** `--publisher`, `--product`, `--description`,
  `--app-version` and `--copyright`.
- **Missing headers fetched.** `py2bin fetch-header nlohmann/json.hpp`.

## Which command to use

| you have | command | what you get |
|---|---|---|
| a Python program that must simply work | `freeze` | your program beside a real interpreter, in one file. Every package works; it runs at Python's speed |
| a Python program to compile | `compile-capi` | machine code that calls CPython for its objects. No source inside; faster on numeric code |
| a small Python program that needs no packages | `compile` | machine code with no Python at all, about 30 KB. Accepts a small subset of the language |
| C or C++ | `cc` | an executable that needs nothing installed |

A `compile-capi` executable uses the CPython on the machine it runs on, unless
you carry one inside as shown below.

Integers in `compile` wrap at 64 bits. `freeze` and `compile-capi` have
Python's unbounded integers.

## Building from a clone with `build.py`

Nothing has to be installed. `build.py` runs the py2bin in the clone it sits
in, finds the files that belong to your program, and makes one file to ship:

```sh
git clone https://github.com/yu314-coder/python_to_binary.git
cd python_to_binary

python3 build.py                                          # asks three questions
python3 build.py path/to/app.py --how compile-capi        # Python
python3 build.py path/to/main.cpp --target windows-x86_64 # C or C++
```

The result goes in a `dist` folder. For C and C++, the other source files
beside the one you name are compiled with it. Add `--auto-fetch` to let it
download a missing runtime, package, header or library, and `--help` to see
every option. `py2bin make` asks the same questions when you installed with
pip.

## Targets

| | x86-64 | arm64 |
|---|---|---|
| **macOS** | `darwin-x86_64` | `darwin-arm64` |
| **Windows** | `windows-x86_64` | `windows-arm64` |
| **Linux** | `linux-x86_64` | `linux-arm64` |

Choose one with `--target`; the default is the machine you are on. All six
have been run on a processor of their own architecture. `darwin-universal2`
writes one file for both Intel and Apple silicon.

## Shipping an application

A macOS app with its own interpreter, and a disk image:

```sh
py2bin compile-capi app.py --target darwin-universal2 \
       --app --name "My App" --icon icon.icns --embed-python --dmg \
       -o "My App.app"
```

A Windows program with Python and a package beside it, built from any system:

```sh
py2bin compile-capi app.py --target windows-x86_64 \
       --auto-fetch --fetch-package psutil --icon app.ico \
       -o dist/MyApp.exe
```

Python, C++ and web files together:

```sh
py2bin compile-capi app.py --native native --include web \
       --app --name App --onefile --embed-python -o App.app
```

Nothing is downloaded unless you ask with an option such as `--auto-fetch`,
and downloads are checked against their published SHA-256. macOS apps are
signed ad hoc, not notarised.

## Speed

Milliseconds for a whole run, start-up included, best of nine on an Apple M4.

| workload | CPython | `compile-capi` | `cc` (C) | `clang -O0` | `clang -O2` |
|---|---|---|---|---|---|
| print one line | 16.6 | 12.8 | 2.2 | 2.0 | 1.9 |
| integer loop | 879.5 | 109.8 | 78.7 | 78.0 | 62.2 |
| function calls | 152.7 | 33.3 | 10.7 | 11.1 | 6.6 |
| float loop | 451.6 | 37.4 | 15.8 | 20.1 | 9.3 |
| sieve over an array | 474.8 | 394.5 | 16.4 | 20.8 | 12.7 |

Method calls, attribute access and creating objects can be slower than in
CPython. Building C++ takes from about ten seconds to a minute for a short
program.

## Known limits

- Compiled Python functions make no frames of their own, so debuggers cannot
  step into them and a traceback does not show your source lines.
- There is no linker: object files and static libraries cannot be used.
- C++ is a subset. Programs that lean on templates and the standard library are
  often refused with a message, as are a class's own `operator new`, methods
  overloaded on `&` and `&&`, and the iterators of `std::deque`.
- `freopen` and `tmpfile` are not provided.
- A compiled Linux program uses the Python installed on that machine; use
  `freeze` on Linux to carry one.

Something that is not supported is refused with a message saying what it is.
If a program builds but gives a different answer from CPython or clang, that
is a bug: please [report it](https://github.com/yu314-coder/python_to_binary/issues).

## More

- [Documentation and source](https://github.com/yu314-coder/python_to_binary)
- [Every option and known limit](https://github.com/yu314-coder/python_to_binary#readme)
- [Examples](https://github.com/yu314-coder/python_to_binary/tree/main/examples)

MIT licensed.
