# python-to-binary

`py2bin` turns Python into machine code using nothing but the Python standard
library. No Cython, Nuitka, mypyc, Rust, C, C++, PyInstaller, PPCI, bootloader,
assembler, linker or SDK - and no `gcc` or `clang` at any point. The only thing
a build needs is an interpreter.

```sh
pip install python-to-binary
py2bin compile-capi app.py --target darwin-arm64 -o app
```

## At a glance

What goes in, what each kind of file passes through, and what comes out.
Source is compiled, headers are read, and everything else is carried -
[each kind of file in detail](#what-happens-to-each-kind-of-file).

<p align="center">
  <img src="docs/file-kinds.svg" alt="What py2bin does with each kind of file: Python, C and C++ source are translated to C and compiled to machine code by py2bin's own compiler; headers are pasted in where an include names them; packages, html, css, js and other files are carried into the bundle unchanged." width="900">
</p>

**Where it stands.** 2,030 tests; a 110-program corpus whose output matches
CPython character for character; 886 of an 889-program corpus likewise, with
the other three not comparable by anything; 1,494 of 1,500 randomly generated
programs; 359 C and C++ programs whose output matches `clang++`, built for all
six targets; eight of twenty-seven benchmark rows faster than the interpreter.
Every one of those numbers is measured, and where a number is not what it
looks like the section that gives it says so.

**All six targets have run on a processor of their own architecture** -
darwin-arm64 here, both Linux targets in containers, and darwin-x86_64,
windows-x86_64 and windows-arm64 on real machines. Nothing in that claim rests
on emulation. macOS can also be built as **one universal binary** that holds
both slices and runs on either machine:

```sh
py2bin compile-capi app.py --target darwin-universal2 --app --dmg -o App.app
```

## The paths through it

**There are two ways to build, and they are the two you choose between:**

- **`freeze` - ship Python with it.** Your program travels beside a real
  interpreter, the way PyInstaller does it. Quickest to build, and every
  Python program works.
- **`compile-capi` - compile it.** Your program is translated to C and that C
  to machine code by py2bin's own compiler. Slower to build; no source and no
  bytecode in the result.

That is the whole decision, and it is the only one `py2bin make` (or
`build.py` in a clone) asks about.

| | `freeze` | `compile-capi` |
|---|---|---|
| **speed** on a 30M-iteration loop | 0.74 s | **0.44 s** |
| **artifact** | 24 MB | **50 KB** |
| **needs Python on the machine?** | no, it carries one | yes, or bundle it |
| **how much Python works** | **everything** | most of it: 886 of an 889-program corpus[^corpus] |
| **third-party packages** | **carried inside** | any the interpreter can import |
| what actually runs your logic | CPython, interpreting | machine code |

**`freeze` is the most complete.** It ships your program beside an interpreter
that runs it, so NumPy, Torch and a GUI toolkit all work exactly as they do
now. Nothing is translated, so nothing is faster; the artifact is the larger
of the two because an interpreter and every dependency are inside it.

**`compile-capi` is the one under active work.** It translates
ordinary Python into C that drives the CPython C API, then compiles that C with
py2bin's own C compiler - the tier Nuitka occupies, with Nuitka's dependency on
clang removed. Almost the whole language goes through, and anything the linked
interpreter can import still works, so a real application with pywebview and
Pillow compiles. Integer loops beat CPython because their locals are held in
registers, and so is float arithmetic; attribute and method access are slower,
because each is a real C-API call where the interpreter has a per-site cache
that reads the object's internals directly. See
[what it supports](#what-compile-capi-supports) for the per-feature table.

### The third tier, which is not one of the two

`py2bin compile` is deliberately out of the table above, because it is not
something to choose between: it accepts a small subset of the language and no
packages at all. Python AST → py2bin IR → optimizer → handwritten
x86-64/ARM64 → ELF, PE or Mach-O. No interpreter in the artifact and none on
the machine: 14× faster than CPython on that loop, in 32 KB that runs on a
bare system. Reach for it when *that* is the point, not when you are deciding
how to ship a program. It is also the compiler behind `py2bin cc`, so C goes
through it whether or not any Python does.

**Its integers are 64 bits wide and they wrap.** That is the one place in
py2bin where a program can be quietly wrong rather than refused, so it is
worth saying plainly: a runtime integer in this tier is a machine word, and
`v = v * 2` run seventy times answers 0 where Python answers
1180591620717411303424. Constants are folded exactly - `2 ** 70` written down
is right - so it is only values the program computes as it runs. Both tiers in
the table use the interpreter's own arithmetic and are exact. If your program
counts past 2^63 anywhere, this is not the tier for it.

The loop above is deliberately unkind to `compile-capi`: its accumulator is
compared against a parameter, which the register analysis cannot claim, so the
fast path is off. On a loop it can claim, the same tier is 1.17× faster than
CPython; a float loop, once the worst row at 0.32×, is 1.06×; and a call to a
small helper is 2.10×, because the call stops existing and the loop around it
becomes machine arithmetic.

## Platforms

What `compile-capi` - the tier that turns your program into machine code that
drives CPython - can target today.

| | x86-64 | arm64 |
|---|---|---|
| **macOS** | ✅ works | ✅ works · 📦 ships a real app |
| **Windows** | ✅ works · 📦 ships a real app | ✅ works |
| **Linux** | ✅ works | ✅ works · 📦 ships a real app |

📦 marks a target that a **complete third-party GUI application** has been
built for and run on real hardware, rather than only a corpus: ManimStudio -
10,100 lines, pywebview, Pillow, manim - as a Windows x86-64 `.exe`, a macOS
arm64 app, and a Linux arm64 executable. All three work. That is a stronger
claim than the corpus makes, and it is the author's own report from real
machines rather than something this repository's test rig can reach.

Each working target is held to the same standard: an 889-program corpus is
compiled for it and every program's output and exit code compared against
CPython's. macOS agrees on 886 and differs on 3; a 100-program slice through
Wine agrees on 93 and differs on 5. The differences are the same ones on every
platform and are inherent rather than open: CPython's "Did you mean" needs a
Python frame to suggest from, the repr of a compiled function really is a
builtin function's, and `"v" is "v"` depends on an interning the compiler does
not reproduce.

All six. Each was built from one program, and the four that can be run on this
machine were run here - darwin-arm64 natively, both Linux targets in
containers, and darwin-x86_64 under Rosetta 2 - answering exactly what CPython
answers. darwin-x86_64 and the two Windows targets have since been run on real
hardware of their own architecture; see below.

**Windows x86-64 has since been run on real Windows hardware**, all three
tiers: the native `.exe`, the frozen `.exe` carrying its own CPython, and the
C-API `.exe` driving a downloaded CPython 3.14. That run is the author's,
on a physical machine, not something measured here - and it was worth doing.
It found four bugs that no amount of reading the images had caught, every one
of them fatal to every Windows program the compiler produced, and every one in
the packaging rather than in the compiled code. They are fixed and covered by
tests; the first three releases of this section describe them.

**darwin-x86_64 has been run on a real Intel Mac** - a MacBookPro16,1 - across
all three tiers, each as a universal binary: the native one, a one-file build,
and a frozen `.app` carrying its own CPython. All pass.

It passes under Rosetta 2 here as well, and the difference between those two
sentences is the most expensive thing in this section. Rosetta ran these
perfectly while they carried **two** faults a real Intel CPU refuses outright:
a misaligned stack at the first call into CPython, and a carried interpreter
whose code signature no longer described it. Rosetta enforces neither SSE
alignment nor dylib signatures. What it can tell you is that a program is
*correct*; it cannot tell you the program is *well formed*, and those are
different questions.

**Windows arm64 passes too**, on a Windows 11 ARM64 virtual machine - which
runs ARM64 instructions on an ARM64 processor, so the generated code is
executed rather than translated. The author's report, like the x86-64 one.

That closes the grid, and closes it properly: **every one of the six targets
has now run on a processor of its own architecture** - darwin-arm64 here, both
Linux targets in containers, and darwin-x86_64, windows-x86_64 and
windows-arm64 on the author's machines. Nothing in that list rests on
emulation or translation any more.

It took the whole way round to get there. Two of the six had only ever been
*read*, which missed four bugs that made every Windows binary unusable; and
the sixth was passing under Rosetta while carrying a fault that stopped it
dead on the hardware it was built for.

**iOS is not a py2bin target and this grid does not claim it.** ManimStudio
also ships on iPad and iPhone
([App Store](https://apps.apple.com/app/id6764472686)), and that build has
nothing to do with this compiler: it is a from-scratch native Swift port
embedding a full CPython 3.14 for `arm64-iphoneos` from
[python-ios-lib](https://github.com/yu314-coder/python-ios-lib), with the
App Store-compliant packaging worked out in
[CodeBench](https://github.com/yu314-coder/CodeBench). It is listed here only
so the four platforms that application runs on are not mistaken for four
targets py2bin can build - iOS forbids the JIT-adjacent and dynamic-linking
freedoms every py2bin tier depends on, and reaching it needs an embedded
interpreter and an Xcode toolchain instead.

### One macOS binary for both machines

`darwin-universal2` writes a single artifact holding an Intel slice and an
Apple silicon slice, the way Apple's own universal2 builds do:

```sh
py2bin compile-capi app.py --target darwin-universal2 --app --dmg -o App.app
py2bin compile      app.py --target darwin-universal2 -o app
```

A universal binary is not a merged program. It is the two programs, whole and
unaltered, behind a small table saying where each begins - which is why this is
arithmetic rather than a second compiler. Each slice keeps its own ad-hoc
signature, because a signature covers the bytes of the image it was written
over and knows nothing about the wrapper they were later placed in. The `.app`
is sealed afterwards over both slices at once, and passes
`codesign --deep --strict`.

What it costs is size: the code is there twice. The interpreter is not - the
python.org framework is already universal2, and a universal bundle simply stops
throwing half of it away.

**`freeze` can do it too**, from a runtime pack that has kept both slices:

```sh
py2bin runtime-pack --universal -o pack
py2bin freeze app.py --runtime-pack pack --target darwin-universal2 --app --onedir -o App.app
```

`--universal` is asked for rather than detected. python.org's framework is
universal whether or not anyone wants a universal bundle out of it, and quietly
keeping both slices would double the size of every bundle built the way they
always were.

**One file works too**, and stores the payload once rather than per slice:

```sh
py2bin freeze app.py --runtime-pack pack --target darwin-universal2 --onefile -o app
```

The archive goes *after* both slices rather than inside each - an image has to
be told where its payload is, not contain it - and both slices are told the
same position in the finished file. That position is not known until the layout
is, and the layout does not move when the position changes, because the command
pads the number to a fixed width; so the launcher is built twice and the second
pass asserts the length did not change.

**Every slice is signed**, including x86-64, which was emitted unsigned for
years because Intel macOS never asked for one. That stopped being harmless when
the two were joined: a fat file is only as signed as its least signed slice, so
one unsigned half made a whole bundle report as unsigned however carefully the
other had been sealed.

One combination is refused with a reason: a universal `.app` **packed into one
file**. Packing re-seals the bundle, a re-signed slice is not always the length
it was, and here that would move the payload the launcher has already been told
the position of. A universal `.app` and a universal one-file each work; it is
only the two together.

**Intel found a second alignment bug, and only Intel could.** System V wants
`rsp` 16-byte aligned *at the call instruction*. An image the kernel starts is
already aligned; one entered through `LC_MAIN` is not, because dyld *calls* it
and its return address is already on the stack. The entry frame was a multiple
of 16, which preserved that 8 and handed every call from the entry a stack
misaligned by exactly that - and the first `movaps` to a stack slot in the
callee raises a general-protection fault. CPython's start-up does one, so a
`compile-capi` binary segfaulted inside `_PyRuntimeState_Init` before printing
anything.

Rosetta 2 does not enforce the alignment, so this ran perfectly on Apple
silicon, corpus and all. It took a crash report from a real Intel Mac, where
`rbp` and `rsp` were both 8 mod 16 in a frame whose prologue leaves `rbp` at 0.
Internal functions were never affected: they `push rbp` first, which corrects
the 8 before anything else happens. It was the entry alone. **Fixed and
confirmed on the machine that found it.**

**A 16 KB alignment rule is the other thing worth knowing here.** A code-signed
x86-64 slice placed on a 4 KB boundary - which is what `lipo` historically
recorded - is killed at exec on Apple silicon, whose pages are 16 KB. Nothing
about the file says so: `codesign` calls it valid, and the same bytes copied
back out to a file of their own run perfectly. Only in place, at the wrong
offset, does it die, and an *unsigned* slice survives it, which is what makes
the symptom so misleading. Every slice is placed on 2**14, as Apple's own
universal2 builds are.

### Building on an iPad

iOS cannot *run* a py2bin binary. It can *produce* one - and this has been
done on a real device, with the artifacts carried off and opened on the
machines they were built for.

py2bin ran inside the embedded CPython of
[ManimStudio for iPad](https://apps.apple.com/app/id6764472686) - the same
`arm64-iphoneos` Python 3.14 from
[python-ios-lib](https://github.com/yu314-coder/python-ios-lib) that
[CodeBench](https://github.com/yu314-coder/CodeBench) ships - and compiled
for three other platforms:

| built on iPadOS | artifact | carried off by | opened on the target |
|---|---|---|---|
| Windows x86-64 | `.exe` | USB | ✅ opens and runs |
| macOS arm64 | `.app`, and a `.dmg` of it | USB | ✅ opens and runs |
| Linux arm64 | ELF executable | USB | ✅ opens and runs |

The table is what the device builds *for*, and iPadOS is not among them: an
App Store app cannot `exec` an arbitrary binary, so there is no such thing as
a py2bin artifact that runs on the tablet that made it. The iPad is a build
machine here, nothing else.

**A program written against somebody else's component builds there too.**
SidecarBridge is a Windows WebView2 app in C++: three sources, a header from
the WebView2 SDK, and the loader DLL that header is for. With `--auto-fetch`
and nothing else named, a folder holding only the three sources produces a
`dist/` with the executable and that DLL beside it, on both `windows-x86_64`
and `windows-arm64`. The header and the library are the only things that came
from anywhere else, and both came over HTTPS from the package that publishes
them - which is the one thing a tablet can do that a toolchain cannot be made
to.

**Why the tablet can do this at all** is the thing worth taking from the
table. py2bin has no compiler, assembler, linker or toolchain behind it - it
writes the machine code, the Mach-O, the PE and the ELF itself, in Python -
so a cross-build is arithmetic and file writing, which is all any sandbox
allows. Held to that claim directly: every target was compiled on this machine
with `subprocess`, `multiprocessing`, `ctypes`, `fcntl`, `pty`, and `os.fork`,
`os.execv`, `os.execve`, `os.posix_spawn`, `os.system` and `os.popen` removed
from the interpreter first. All six builds - `compile-capi` and `compile`,
across macOS, Linux and Windows - produced correct binaries with none of them
present. Nothing on that path asks the operating system for anything iOS
withholds.

The **native** tier (`py2bin compile`, no CPython at all) targets all six, and
**freeze** targets whatever it has a runtime pack for. This grid is about
`compile-capi` because that is the tier with the interesting constraint: it has
to bind an external interpreter through the platform's own dynamic linker.

## Using it

Installed:

```sh
pip install python-to-binary
py2bin compile-capi app.py --target darwin-arm64 -o app
```

From a checkout, which needs nothing installed at all:

```sh
git clone https://github.com/yu314-coder/python_to_binary.git
cd python_to_binary
PYTHONPATH=src python3 -m py2bin compile-capi app.py --target darwin-arm64 -o app
```

The two are the same program; `py2bin` is a console script and
`python3 -m py2bin` is the module. Everything below works either way.

| command | what it does |
|---|---|
| `make` | three questions, then a bundle - the way in with nothing to type |
| `compile-capi` | Python → C driving the CPython C API → machine code |
| `compile` | Python → machine code, no CPython anywhere |
| `compile-c` | py2bin's own C compiler, on your C |
| `freeze` / `bundle` | ship the program beside an interpreter |
| `aot-plan` / `aot-build` | refuse to build unless every operation is CPython-free |
| `targets` | list the targets this build knows |

## How it is put together

Nothing here wraps a toolchain; each stage is a module you can read.

```
src/py2bin/
  capi_emit.py        Python AST  ->  C that calls the CPython C API
  capi_ints.py          which locals may live in a machine register
  c_preprocessor.py   #include, macros, conditionals
  c_frontend.py       C  ->  py2bin IR (the integer and pointer language)
  native/
    ir.py             the IR itself
    optimizer.py      constant folding, dead code, write merging
    arm64.py          IR  ->  ARM64 instructions
    x86_64.py         IR  ->  x86-64 instructions, System V and Microsoft x64
    formats/
      macho.py        Mach-O, static and dyld-binding
      pe.py           PE32+, with a multi-DLL import table
      elf.py          ELF
  freezer.py          bundling: interpreter, packages, pruning, archives
  cabi.py             the vetted CPython entry points, callable from Python
  cabi_tables.py        which library each one lives in - no ctypes, so a
                        build never imports it
  requirements.py       what a program needs from an index, worked out from
                        what it imports - and never guessed at
  runtime_fetch.py      verified downloads, through a downloader a caller
                        outside this package may replace
```

So `compile-capi` on a program is five stages, all of them here:
`capi_emit` → `c_preprocessor` → `c_frontend` → `native.x86_64`/`native.arm64`
→ `native.formats.macho`/`pe`.

## What happens to each kind of file

A project is rarely one language. This is what py2bin does with each kind of
file it is handed, and where each one ends up. The short version: **source is
compiled, headers are read, and everything else is carried.** The diagram is
[at the top of this page](#at-a-glance).


Every arrow in the upper half of that diagram is a module in `src/py2bin/` written in Python.
There is no step where a file is handed to `clang`, `gcc`, a linker or an
SDK, on any of the six targets.

| kind of file | what py2bin does with it | where it ends up |
|---|---|---|
| `.py` - the entry and what it imports from your project | `compile-capi`: translated to C, then to machine code. `freeze`: copied unchanged | inside the executable, or as source beside an interpreter |
| `.py` / `.so` / `.pyd` - third-party packages | never translated; resolved from what the program imports and carried as wheels' contents | `site-packages` in the bundle |
| `.c` | preprocessed and compiled by py2bin's C compiler; several files become one translation unit | an executable of its own |
| `.cpp`, `.cc`, `.cxx` | translated to C first, then compiled as C | an executable of its own |
| `.h`, `.hpp`, `<name>` | read where an `#include` names them; never compiled alone | nowhere - they are part of the source that included them |
| `.html`, `.css`, `.js`, `.mjs`, `.wasm` | carried, hashed and listed in the bundle's manifest; not parsed, minified or rewritten | beside the program, byte for byte |
| anything else the program opens - images, fonts, JSON, templates, models | carried | beside the program, byte for byte |
| `.dll`, `.dylib`, `.so` your C calls into | named with `--library`; its exports are read so calls can be bound | imported by the executable, or folded in with `--onefile` |

### Python

`py2bin compile-capi app.py` parses `app.py` with the standard `ast` module
and follows its imports. A module that belongs to **your project** is
translated; a module that belongs to **a package** is left to the interpreter
the executable links against.

1. **`capi_emit`** turns each module into C. A Python function becomes a C
   function; `a + b` becomes a call such as `PyNumber_Add`; attribute access,
   calls, exceptions, generators, classes, closures and `async` are each
   written out as the C-API calls the interpreter itself would make. Helper
   passes decide what may be cheaper than that: `capi_ints` and `capi_floats`
   find locals that can live in a machine register, `capi_inline` removes
   calls to small helpers, `capi_cells` gives captured variables a cell,
   `capi_generators` turns a generator into a resumable object.
2. Each module's body runs under a frame of its own, so `sys._getframe`,
   tracebacks and libraries that read their caller's globals (pydantic is
   one) see what they expect.
3. The C that comes out goes through the same compiler your own C does -
   the lower half of the diagram - and becomes one executable.

A construct the translator does not implement is **refused by name, with the
file and line**; it is never translated into something that runs and answers
differently. [What `compile-capi` supports](#what-compile-capi-supports) is
the per-feature table.

The executable still needs CPython for the objects it handles. Either it uses
one already on the machine, or `--embed-python` puts a runtime and the
packages the program imports inside the bundle. Packages are worked out from
the imports and the installed metadata - never from a list of names.

`py2bin freeze app.py` does none of the translation: the program, a real
interpreter and every dependency are copied into a bundle with a small native
launcher in front. Everything Python can do works, because Python is doing
it.

`py2bin compile` is the third route, for the small subset that needs no
interpreter at all: Python AST → IR → machine code, with nothing of CPython in
the result.

### C

`py2bin cc main.c` (or a `.c` found by `build.py`, or `--native DIR` beside a
Python program):

1. **Every `.c` beside the one holding `main` is joined into one translation
   unit.** py2bin has no linker, so a project of several files is compiled as
   one, and a diagnostic still names the file and line it was written on.
   Two files may each keep a `static helper` to themselves, as they may
   when compiled apart: where a `static` name of one file meets a file-scope
   name of another, the private one is given a spelling of its own first.
2. **`c_preprocessor`** resolves `#include`, expands macros and takes `#if`
   branches for the target being built - `_WIN32`, `__APPLE__`, `__aarch64__`
   and the rest are set for the *target*, not for the machine doing the
   build.
3. **`c_frontend`** parses C into py2bin's IR: integers, floats, pointers,
   structs, unions, bit-fields, function pointers, variadic calls.
4. **`native.optimizer`**, then **`native.arm64`** or **`native.x86_64`**
   (System V and Microsoft x64 calling conventions), then
   **`native.formats`** writes the Mach-O, PE or ELF file directly.

The C standard library is not borrowed from the system. `malloc`, `printf`,
`strlen`, `sqrt` and the rest are C that py2bin ships and compiles along with
your program, on top of the handful of operating-system calls each target
provides.

### C++

A `.cpp`, `.cc` or `.cxx` file takes one extra step in front: **`cpp_frontend`
translates it to C**, the way the first C++ compiler did, and that C then goes
down the path above.

- a class becomes a struct and functions taking a pointer to it; a virtual
  method becomes a slot in a table the object points at;
- a template is copied out once per set of arguments it is used with;
- an overloaded function or operator becomes a function with a name of its
  own, chosen from the types of the arguments;
- constructors and destructors are called where the object's lifetime begins
  and ends, including on every way out of a block;
- `throw`, `try` and `catch` are written out as checked returns - there is no
  unwinder;
- a lambda becomes a function and, if it captures, a struct holding what it
  captured;
- references become pointers; namespaces become prefixes.

The standard library is py2bin's own, written in the same C++ subset and
translated with the program: `<iostream>`, `<string>`, `<vector>`, `<map>`,
`<unordered_map>`, `<set>`, `<list>`, `<deque>`, `<queue>`, `<stack>`,
`<array>`, `<tuple>`, `<optional>`, `<variant>`, `<functional>`, `<memory>`,
`<algorithm>`, `<numeric>`, `<sstream>`, `<fstream>`, `<iomanip>`,
`<stdexcept>`, `<type_traits>`, `<chrono>`, `<thread>`, `<mutex>`, `<atomic>`
and more. Output is checked against `clang++` program by program.

What the translator cannot follow is **refused by name** rather than guessed
at. [C++, translated to C](#c-translated-to-c) has the full account.

### Headers: `.h`, `.hpp` and `<name>`

A header is never compiled on its own. It is text that is pasted in where an
`#include` names it, so what matters is *which file is found*. In order:

1. for `#include "name.h"`, the directory of the file doing the including;
2. every directory given with `--include` (`build.py`) or `--include-dir`
   (`py2bin cc`), in the order given, plus `include/`, `inc/`, `headers/` and
   `src/` beside the program, which are searched without being asked;
3. the headers py2bin ships: the C standard headers (`stdio.h`, `stdlib.h`,
   `string.h`, `math.h`, `stdint.h`, `time.h`, ...), the C++ standard headers
   above, and its own `windows.h` family for Windows targets.

**Yours wins.** A project's own `vector` or its own copy of an SDK header is
used ahead of py2bin's.

**There is no system include path.** `/usr/include`, Xcode's SDK and Visual
Studio's headers are never opened - which is why the same source builds the
same way on any machine, and why a Windows `.exe` can be built on a Mac.

**A header nobody has** stops the build with its name. With `--auto-fetch`
py2bin looks it up and downloads it - a package index for a vendor SDK header,
a source host for a header-only library such as `nlohmann/json.hpp` - puts it
where the preprocessor can see it, and tries again. Without that flag a build
never touches the network.

In C++ the same header is translated together with the file that includes it,
so a class template declared in a `.hpp` is available to every `.cpp` of the
project. A header that picks a branch with `#if` is preprocessed for the
target before it is translated.

A header only *declares* what a library holds. The functions themselves come
from the `.c`/`.cpp` files of the project, or from a shared library named with
`--library NAME`, whose export table py2bin reads directly.

### HTML, CSS, JavaScript and every other file

These are **data**. py2bin does not parse, compile, minify or rewrite them: an
`.html` file arrives in the bundle with the bytes it had, and the web view or
the browser that opens it is what reads it.

What py2bin does do is make sure they are *there*:

- **Named**: `--include web` carries a file or a whole directory.
- **Found by reading**: `build.py`, `py2bin make` and `py2bin compile-capi
  --find-assets` read where the program
  says its files are - `webview.create_window("App", "ui/index.html")`,
  `Path(__file__).parent / "pages" / "index.html"`, a constant built from
  either - and carry that. There is no list of folder names it has to be
  called.
- **Found by running**: the program is then started once during the build
  with its file-opening calls watched, and whatever it opened is added to
  what reading found. `--no-watch` turns that off.

In a frozen bundle every `.html`, `.css`, `.js`, `.mjs` and `.wasm` file is
also listed in `py2bin-freeze.json` with its size and SHA-256, so what shipped
can be checked against what was built.

At run time the files sit where the program expects them relative to itself,
so code that opens `os.path.dirname(__file__) + "/web/index.html"` works
unchanged. With `--onefile` they are folded into the executable along with
everything else and unpacked when it starts.

### All of it at once

```sh
py2bin compile-capi app.py --native native --include web \
       --app --name App --onefile --embed-python -o App.app
```

| in the project | becomes |
|---|---|
| `app.py` and your own modules | machine code in `App` |
| `native/*.c`, `native/*.cpp`, `native/include/*.h` | a helper executable for the same target, reached with `subprocess` |
| `web/index.html`, `web/app.css`, `web/app.js` | the same three files inside the bundle |
| `import numpy`, `import webview` | those packages, carried with a CPython runtime |

The Python and the C do not merge into one image - there is no linker - so
what is one file is the *delivery*, not the linkage.

## Bundling an application

One command turns a Python program into a macOS `.app` that carries its own
interpreter and its own packages:

```sh
py2bin compile-capi app.py --target darwin-arm64 \
  --app --name "My App" --icon icon.icns \
  --embed-python --site ../Resources/site-packages \
  --bundle-site /path/to/venv/lib/python3.14/site-packages \
  --prune-unused --zip-stdlib \
  -o dist/MyApp.app --clean
```

What each part does:

| flag | effect |
|---|---|
| `--app` | write a `.app` bundle rather than a bare executable |
| `--embed-python` | carry the interpreter, so the result runs on a Mac without Python |
| `--bundle-site DIR` | copy a virtualenv's packages into the bundle |
| `--site DIR` | where the program looks for them, relative to the executable |
| `--prune-unused` | drop modules the program cannot import, plus `.dSYM` debug companions |
| `--keep-module MODULE` | carry a module `--prune-unused` would drop because nothing imports it by a written-out name - a plugin picked from a setting; repeatable |
| `--keep-source` | leave the carried packages' `.py` files in the bundle, bytecode beside them in `__pycache__` |
| `--zip-stdlib` | pack the carried library into the `pythonXY.zip` the interpreter already reads |
| `--exclude MODULE` | drop something the static walk had to keep - see below |
| `--crash-log` | write `<name>-crash.txt` beside the app if it dies, so a failure on someone else's Mac leaves evidence |
| `--dmg` | also write a compressed `.dmg` beside the `.app` - see below |
| `--include PATH` | carry a file or directory beside the program - web assets, templates, anything it opens rather than imports |
| `--find-assets` | read the program for the files and directories it opens and carry each, as `--include` would; nothing is run |
| `--onefile` | fold the bundle into its own executable, so the `.app` holds one real file |

`--exclude` is for what the walk cannot work out. Pillow is the case that
matters: `Image.init()` imports whatever plugin sits beside it, so a static
walk keeps them all, and each optional codec holds its native library alive.
Naming both halves drops the plugin, the extension, and the library behind it:

```sh
  --exclude PIL.AvifImagePlugin --exclude PIL._avif \
  --exclude PIL.ImageFont --exclude PIL._imagingft
```

That took 7 MB off the bundle below. What the program can then no longer do is
the caller's to judge - dropping `_avif` means an AVIF file stops opening.

### Bundling for Windows

A Windows target has no `.app` to wrap: the executable, the interpreter and
the packages share one directory. One command assembles it:

```sh
py2bin compile-capi app.py --target windows-x86_64 --crash-log \
  --runtime /path/to/embeddable-cpython \
  --bundle-site /path/to/site-packages \
  -o dist/win/MyApp.exe
```

| flag | effect |
|---|---|
| `--runtime DIR` | copy an embeddable CPython in beside the executable |
| `--bundle-site DIR` | copy packages into `Lib\site-packages` **and name it on the interpreter's path** |
| `--crash-log` | write `crash.txt` beside the program if it dies |
| `--auto-fetch` | download the interpreter instead of being told where one is |
| `--icon FILE.ico` | the icon the executable carries |
| `--publisher NAME` | the company the executable names in its version resource |
| `--product`, `--description`, `--app-version`, `--copyright` | the other things it says of itself - see *who an executable says it is from* |
| `--fetch-package NAME` | download that project's wheel for the target and unpack it in; repeatable |

### C, and a project of several files

py2bin has its own C compiler, so a C program is a native executable the same
way a Python one is - and with the same absence of a toolchain behind it:

```sh
py2bin cc main.c util.c parser.c -I include -o app
```

Name every `.c` file. **There is no linker**, so the whole program is compiled
as one translation unit; a project split across several files is joined into
one before it is compiled, the way a unity build has always got a single
translation unit out of many. Headers need nothing special - an include guard
is exactly what makes including one twice harmless. A diagnostic still names
the file the mistake is in, because the joined text is mapped back before
anything is reported.

Two files that each define the same `static helper` will collide, which
separate translation units would have allowed. That is reported against the
real file and line rather than guessed at.

`build.py` and `py2bin make` offer a `.c` program the same way they offer a
`.py` one: any `.c` beside it that does not define its own `main` is compiled
with it, and an `include/` directory beside it is searched.

**A `static` object inside a block** is one object with the scope of the name
that declares it, and it keeps its value between calls. That used to be
refused, and for a reason: py2bin inlines a body rather than calling it, so a
function compiled into three call sites would have got three objects instead
of the one C promises. The slot is keyed by the declaration itself now, so
every inlining of that body names the same one — and the initial value is
written with the file-scope objects, because a store where the declaration
stands would run again on every call.

**`printf` is compiled, not called.** The format is read at compile time and
the formatting code is emitted for it, which is why there is no C library
underneath. It writes `%d %i %u %x %X %o %c %s %f %F %e %E %g %G` with the
`h`/`hh`/`l`/`ll`/`z` length modifiers, a precision on the floating ones, and
the `-`, `+`, space and `0` flags with a field width — `%5d`, `%-8s`,
`%08.2f`, `%+d` all pad exactly as C says, including putting the zeros of a
zero-padded field after the sign rather than before it. A width given as `*`
is refused with the reason: it comes from an argument, and the format is read
before there are any.

`sprintf` and `snprintf` are the same formatter pointed at a buffer instead of
at stdout. `snprintf` keeps what fits and answers the length it *would* have
written — which is what lets a caller ask how much room to make — and puts the
terminator where the copy stopped. A size of zero writes nothing at all, as C
says. A program that defines its own `printf`, `sprintf` or `snprintf` gets
that one; these are only what a program calls without having written.

`swprintf` and `swprintf_s` are the same formatter again, storing two bytes a
character on Windows and four elsewhere - whatever `wchar_t` is on the target.
`%ls` reads a wide string and everything else writes the same characters it
always did, one to a cell instead of one to a byte. C++'s array overload -
`swprintf_s(buffer, L"...")`, with no count - takes its room from the array it
is writing to, which is the whole reason a program reaches for it.

**Variadic functions** work, and `<stdarg.h>` is the typedef that goes with
them. The arguments past the named ones are promoted the way C promotes them —
narrow integers to `int`, `float` to `double` — and written into a run of
eight-byte cells whose address travels as one more argument; so a `va_list` is
a pointer into those cells, `va_arg` is a load and a step forward, and `va_end`
has nothing to undo. Passing it as an argument rather than finding it in the
frame is what makes it work the same whether the callee was inlined or really
called, and it means a `va_list` can be handed on to another function, which is
how every logging helper in C is written.

**`#pragma`.** C says an implementation ignores a pragma it does not
recognise, and py2bin now does: `once` is honoured, `pack` is implemented,
and everything else is read and dropped. It used to be the other way round —
an allowlist of pragmas that were tolerated and a hard error for the rest —
which stopped ordinary headers on their first line, `WebView2.h` beginning
with `#pragma warning( disable: 4049 )`. The set of pragmas a compiler can be
handed is unbounded; the set that means anything here is not.

The exception is a pragma that would make py2bin emit something *else* if it
obeyed, and those are refused by name with the sentence saying what honouring
one would have changed: the ones that lay a struct out by another ABI's rules
(`ms_struct`, `align`, `scalar_storage_order`), rename a definition (`weak`,
`redefine_extname`), or place one in a section of its own (`section`,
`code_seg`, `init_seg`). Ignoring one of those is how a compiler silently
changes an ABI.

`#pragma pack` is implemented rather than ignored for the same reason: a cap
on how far a member may be padded forward and on the struct's own alignment,
with `push`, `pop`, a bare `pack()` to go back to the ABI's answer, and a
refusal for a width that is not a power of two.

`_Pragma("...")`, the operator spelling, is expanded too — a macro has to use
it, because a directive is not a token.

**Bitfields** are laid out, read and written. A field takes the next free
bits and moves on only when it would otherwise cross a boundary of its *own*
declared type, so `unsigned char a : 3; unsigned int b : 5;` is four bytes
with both fields in the first one — not the eight it used to be, when a
neighbour of a different declared width started a fresh unit. Under a
`#pragma pack` there is no such boundary and the fields go in tight. Sixty
shapes are checked against clang byte for byte, which is the only test that
sees this: each field still read back whatever was written to it, so nothing
but the bytes said the struct was laid out differently.

A read shifts down and masks, and a signed field gets back the sign its own
width carries — three bits holding -1 read as -1 and not as 7. A write is a
read-modify-write, so the fields beside it keep their values. `: 0` closes the
unit without taking any of it, and aligns to the declared type's own boundary
even under a pack. An unnamed field pads without being reachable, and `&f.a`
is refused with the reason, because a bitfield has no address of its own. A
packed field whose bits end up spread wider than its own type is refused by
name: a field is read with one load of its declared width, and there is no
such load for those.

**Braced initialisers** work for whatever they nest: `struct P a = {1, 2}`, a
struct inside a struct, an array of structs, a two-dimensional array, a string
member, a union, a partly-filled list (C zero-fills the rest, and so does
this), and any of them at file scope. The inner braces may be left out, which
is what C says they mean: a value standing where an aggregate goes is the
first thing *inside* it, and as many values as it needs are taken. One entry
point initialises whatever is at an address, of whatever shape it is, because
a member may be an array or a struct or a scalar and C nests them freely.

**What it is not.** py2bin's C compiler implements C and ships its own copies
of the standard headers (`stdio.h`, `stdlib.h`, `string.h`, `ctype.h`,
`math.h`, `assert.h`, `wchar.h`, `uchar.h`, `stdint.h`, `inttypes.h`,
`limits.h`, `float.h`, `stddef.h`, `stdbool.h`). The ones with functions in
them - `string.h`, `ctype.h`, `math.h`, the allocator in `stdlib.h` - are
written in C and compiled like any other source, so they can be read rather
than taken on trust. It has no system include path: a real system header uses
compiler extensions this does not implement.

**Your own headers are found; a platform SDK's are not.** A folder called
`include`, `inc`, `headers` or `src` beside the program is searched without
being asked, and anywhere else is `--include DIR` (`build.py`) or
`--include-dir` (`py2bin cc`), repeatable. What that will *not* get you is a
vendor SDK: `WebView2.h` and its like are COM — `MIDL_INTERFACE`,
`STDMETHODCALLTYPE`, `__declspec(uuid)`, pure-virtual vtables — and pull in
half the Windows SDK behind them. Finding the file does not help, because the
file is written in a language this compiler does not implement. That is a real
ceiling and not a missing flag.

**A header that is not on this machine can be fetched.** `--auto-fetch`
(`build.py`) says that a header py2bin cannot find here may be looked up and
downloaded; without it nothing reaches the network, which is what keeps a
build the same on a machine that has none. Two places are searched, and which
one first is decided by the name: an include with a directory in it, or one
spelled `.hpp`, belongs to a library published as source, and a bare `.h` is
what a vendor ships in a package.

```
python3 build.py app.cpp --auto-fetch
py2bin fetch-header nlohmann/json.hpp --into vendor
py2bin fetch-header thing.h --from https://example.com/thing.h --into vendor
python3 build.py app.cpp -D SOME_MACRO -I vendor
```

`-D NAME` (or `--define NAME=VALUE`, repeatable) is how you answer a header
that asks for a macro.

**A `#error` says why it was reached.** A header that falls through every
branch of an `#if`/`#elif` chain and stops is telling you what it wanted, so
py2bin lists the branches that did not hold:

```
winnt.h:2638:3: #error You must define NtCurrentTeb() for your architecture
  Reached because none of these held:
      #ifdef WINE_UNIX_LIB
      #elif defined(__i386__) && defined(__GNUC__)
      #elif defined(__x86_64__) && defined(_MSC_VER)
      ...
```

That is the whole answer to "what do I do about this": each line names what
that branch needed, and you can see whether any of them is something you can
arrange. It replaced a guess — py2bin used to read the word "define" in a
`#error` and suggest `-D`, which is wrong here, because that chain never
tests whether `NtCurrentTeb` is defined.

A platform header — `rpc.h`, `objbase.h` — is never published on its own and
is never in a repository named after it: it belongs to a *set*. Those sets are
searched by path, and what comes down is the closure over the header's own
`#include` lines rather than the directory it sits in, which is a few dozen
files where the directory is a few thousand. A small library's directory is
taken whole, because that directory *is* the library.

Each build says which package or repository a header came from, so you can
judge it. What arrives is a header and not a toolchain: whether py2bin's C
understands what is inside it is a separate question, answered by the compiler
in the usual way.

Two sets of Windows headers are known, and which is tried first was decided by
walking both closures and counting. Taking `rpc.h` from each: one gives 80
headers and cannot resolve 11, every one of them a COM header generated from a
`.idl`; the other gives 144 and cannot resolve 13, two of which are its own
core headers — and *every* header in that set includes those at the top,
unconditionally, so nothing from it compiles at all. The first is tried first
for that reason. A fetch says which files a set does not publish, so you can
see what it left out rather than discovering it one build at a time.

**Some headers cannot be fetched by anyone**, and a Windows one usually cannot
be *compiled* here either. A COM header is generated from a `.idl` at build
time and a platform set writes its own core header at configure time — neither
exists as a file. And the parts that do exist are written for one of two
specific compilers: `winnt.h` picks its `NtCurrentTeb()` by testing `__GNUC__`
or `_MSC_VER`, and every branch is inline assembly or that compiler's
intrinsics. py2bin is neither compiler and implements neither, and it does not
claim to be one — a header that believed it was would reach for builtins that
are not there and produce something plausible and wrong instead of a refusal
that says where it stopped. That is a decision, not an oversight: py2bin will
not define another compiler's identity macro to get past a `#error`.

Where such a header offers a branch for a compiler that is neither, `-D` will
take it — that set's `NtCurrentTeb()` has one, and choosing it moves the wall
from `winnt.h` to `winsock.h`. Read what the macro means before you use it:
that one selects a different view of the platform, so it gets further without
getting closer. What gets a program to a COM library is declaring by hand the
two or three interfaces it actually calls, which py2bin's vtables express
directly.

**Which is why `<windows.h>` is py2bin's own too.** Microsoft's is tens of
thousands of declarations written in extensions this compiler does not have.
py2bin ships the part a program usually wants - the types (`DWORD`, `HANDLE`,
`LPCSTR`, ...), the constants, and prototypes for about thirty functions from
`KERNEL32` and `USER32`: `Sleep`, `GetTickCount`, `GetStdHandle`, `WriteFile`,
`CreateFileA`, `SetConsoleOutputCP`, `MessageBoxA`, `MultiByteToWideChar` and
so on. A window is there too - `RegisterClassExW`, `CreateWindowExW`, the
message loop - and so is COM: `CoInitializeEx`, `CoCreateInstance`,
`CoTaskMemFree` and the three `Sys*String` calls. Calling *through* a vtable is
something py2bin could always express; those are how a program comes by the
pointer to call it on, which is what it had no way to do.

**A generated COM header compiles.** The vendor's own `WebView2.h` - 68,921
lines of MIDL output, straight out of the NuGet package - builds for both
Windows targets, and a program that calls through it lands on the slots the
vendor's own tables put its methods at.

MIDL output declares every interface twice and chooses between them:

```c
#if defined(__cplusplus) && !defined(CINTERFACE)
    /* C++ classes */
#else
    /* a table of function pointers */
#endif
```

py2bin defines no `__cplusplus`, so the second is the branch taken - and the
second is the branch it wants, because a COM object *is* that table. What was
needed to read it was small and ordinary once the shape was clear: `sal.h` and
the annotations, `CONST_VTBL`, `STDAPI`, `DEFINE_ENUM_FLAG_OPERATORS`, the
fixed-width `UINT32` family, `IUnknown` and `IStream` in their C shape,
`VARIANT`, `EventRegistrationToken`, and `__declspec` read and dropped -
except `align`, which decides layout and is refused rather than dropped.

Two things in the C front end, both of which every real header needs: an
enumeration constant may now stand in a constant expression, which is how a
generated enum is written (each entry is the one before it plus one), and an
enumerator may be `0xffffffff`, which is how a flag enum spells all its bits.

**A header may ask what this compiler has.** `__has_feature(x)`,
`__has_builtin`, `__has_attribute`, `__has_cpp_attribute` and the rest are
operators rather than macros: they take an argument, and a compiler that does
not have the thing still has to read past it. Left to the rule that turns an
unknown identifier into 0, each became `0(x)` and the `(` was a stray - which
stopped a standard C++ header on its first line of feature detection.
py2bin answers no to all of them, which is what makes a library take the
portable path it keeps for compilers without the extension, and answers
`__has_include` truthfully by looking.

**A class template may be written again for a shape of argument.**
`template <class T> struct is_pointer<T *>` is the whole mechanism a traits
header is made of, and it works now, along with the full form
(`template <> struct Name<int>`). Which copy a use gets is decided the way
C++ decides it: the narrowest pattern that fits. A type named outright beats
one written around a parameter, `T **` beats `T *`, and `<T, T>` - which says
the two arguments are the same type - beats `<T, U>`, which says nothing.

**`class X final { ... };` is a class**, and used not to be. It reads exactly
like `Type name { ... };` - a name, a space, a name, a brace - and the pass
that rewrites a brace initialiser took it for one: the class came out as
`X final( ... );`, turned inside out, with every member after it lost. Any
class written with `final` was destroyed silently. `final` and `override` are
now dropped where they stand, both being checks C++ makes that C cannot.

**A `using` alias written inside a class** is that class's name for a type,
and is resolved wherever the class says it - in its body and in its methods,
spelled out or bare. `using Handler = std::function<void(const string&)>;` is
how a class declares what it will call back into.

**A template may be written inside a template.** `ComPtr<T>::As` is one, and
it could not be read before: a member template's calls are on objects of a
type that does not exist until the class around it has been written out, and
the pass that expands member templates ran first and threw it away as unused.
It runs again afterwards now, and what a member template takes may be spelled
in terms of another template - `As(ComPtr<U> *other)` says what it was handed
only that way - so deduction takes a parameter's spelling apart against the
argument's. Each copy of a class template gets its own copies of the member,
which is what two `ComPtr`s of different interfaces each having an `As`
means.

**`<wrl.h>` is py2bin's own**, which is what a WebView2 program includes for
`ComPtr<T>` - a pointer that counts, releasing what it held when it is given
something else or goes out of scope. `__uuidof(T)` is the `IID_T` a generated
header writes out beside the interface.

**A parameter may stand for however many arguments are left.**
`template <class... Ts>` is a pack: `sizeof...(Ts)` is how many there are,
`Ts...` is the types, and a parameter declared `Rest... rest` becomes one
parameter each. A pack of nothing is a pack. Recursion over one stops the way
C++ stops it - an ordinary function is preferred to a copy of a template, so
`total(int)` written out by hand is the end of `total(int, Rest...)`.

**And a function's return type may decide whether it is a candidate at all.**

```cpp
template <class T>
typename enable_if<is_pointer<T>::value, int>::type kind(T v) { return 1; }
template <class T>
typename enable_if<!is_pointer<T>::value, int>::type kind(T v) { return 2; }
```

Where the guard says no there is no `type` in it, and a function whose return
type does not exist is not a candidate - another of the same name answers the
call instead. That is what SFINAE means and it is what py2bin does: the guard
is worked out for the arguments the call deduced, the class it names is
written out, and if the member is not in it the copy is never made.

**So `<type_traits>` is py2bin's own now**, written the way the standard
describes each answer rather than the way a real library implements it: a
general class that says no and a narrower one that says yes. `is_same`,
`is_pointer`, `is_reference`, `is_const`, `is_void`, `is_integral`,
`is_floating_point`, `is_signed`, `is_unsigned`, `remove_reference`,
`remove_pointer`, `remove_const`, `remove_volatile`, `add_pointer`,
`add_const`, `conditional`, `enable_if`, `integral_constant`, and
`true_type`/`false_type`.
It costs nothing at run time: the copies are made while translating and the
answer is a constant before any code runs.

**The subset was probed rather than assumed.** Forty-eight programs written
across the corners of the language - templates, virtual dispatch, operator
overloading, the containers, lambdas, destructors, strings, statics and
namespaces, the heap, references, plain control flow, structs and unions,
exceptions, conversions, the smart pointers - each built by py2bin and by
`clang++`, run, and the two answers compared. Nineteen disagreed. Five of
those compiled without a word and printed something else, which is the half
worth reading first:

*A `static` local was constructed on every call.* `static Counter c;` inside a
function is built once, the first time control reaches it; this built it each
time through, so a counter that should have answered 1, 2, 3 answered 1, 1, 1.
The flag C++ keeps out of sight is written out now.

*A destructor ran before the answer was read.* C++ works out the returned
value and then takes the scope apart. This did it the other way round, so
`return alive;` in a scope whose destructor decrements `alive` answered with
the count afterwards. The value goes into a temporary first.

*A temporary hoisted out of an unbraced loop body left the loop.* `for (...)
grid[i] = Cell(i * 10);` needs somewhere to build the `Cell`, and everything
here that needs somewhere writes it in front of the statement it found - which
in front of a body with no braces is *above the `for`*, out of the scope, and
out of reach of the `i` it was built from. So the braces C++ lets you leave
out are written in, once, before any of those passes run. Nothing about the
program changes: a block holding one statement is that statement.

*`std::unique_ptr<T> b = std::move(a);` copied the pointer.* `std::move` is a
cast and nothing survived it, so both held the same object: `a` still answered
as though it owned one, and both destructors freed it. Building a `unique_ptr`
from another transfers now. That is not a liberty - a program that *copies* a
`unique_ptr` does not compile in C++ at all, so a move is the only thing it
can ever have been.

*A method answering an object, called in another method's `return`, lost the
caller's space.* An object is answered through a pointer the caller provides;
this emitted the call without it. It was in py2bin's own `std::string`.

The rest failed loudly, which is the right way to fail but still a gap:
`std::vector` of a plain struct could not `push_back` one; `catch (const T &e)`
- the form C++ asks for - built a value from a cast integer, because the
qualifier hid the class name; `friend` functions and free operators had
nowhere to go; `template <int N>` crashed; a `const T &` parameter deduced
nothing from a value argument, which is how nearly every such call is written;
`Class::staticMember()` lost its class if the class also held an enum;
`b.add('x').add('y')` - a builder, and any other chain of reference returns -
was invisible to two passes at once, because both read the text in the
stretches between its literals and the statement was split across two of them.

Each is a program in the corpus now, so each is checked on every sweep.

**A C header under its C++ name is found by rule.** `<cstdarg>` is
`<stdarg.h>` and `<cstdio>` is `<stdio.h>`; C++ renames each C header by
dropping the `.h` and putting a `c` in front, and says the two hold the same
things. Which ones exist is asked of the headers py2bin's C ships rather than
kept as a list beside them - written as a list it went stale, and a program
including `<cstdarg>` was told py2bin does not implement it while
`<stdarg.h>` sat in the same build.

**Ten more of the language, found by asking what it still could not do.**
Fourteen programs written against features nothing here had been asked for.
One of them built. Thirteen do now.

*A function template whose result is a template* - `template <class T>
std::vector<T> collect()` - was not read as a function at all. The pattern
that finds one reads a return type as word characters and stars, and `<T>` is
neither, so a great many of the functions in a real header were invisible.
That one blocked the rest: py2bin's own `<optional>` could not be written
until it was fixed.

*Variadic templates* unrolled correctly and never stopped. `total(1)` matches
both `total(T)` and `total(T, R...)` with nothing in its pack, C++ picks the
first as the more specialised, and this picked the second - so the last step
of every recursion called `total()` with no arguments. The copy without a
pack is tried first now, and a call it settles is not offered to a copy with
one. Only to a copy with one: two guarded copies of a name both deduce, the
guard being what tells them apart, so neither may shut the other out.

*`if constexpr`* is chosen while translating, which is the point of it: the
arm that loses is the arm C++ never compiles, and left as an ordinary `if`
both reach the C compiler. The condition is worked out from literals, from
`sizeof` of a type whose size is the same on every target, and from the
constants a trait's `::value` becomes - and where it cannot be settled it is
refused, because guessing which arm survives is the one thing that must not
happen.

*Structured bindings*, *`new` on a plain struct* - which emitted an allocator
it never defined - and `<optional>`, `<list>`, `<deque>` and `<tuple>`, each
written in py2bin's own subset. `std::get<0>(t)` is rewritten to the member
it names, because it spells one template argument and leaves the rest to be
deduced, which is a shape nothing here writes out.

**Multiple inheritance, as far as it can go without being wrong.** A class may
name several bases now. The first is at offset zero, as it always was; the
rest are members after it, and reaching one means naming the member it
became - so what used to be a depth counted along one chain is a *path*
along whichever chain the base is on. Construction and destruction run in the
order C++ says, both ways round.

**And the pointer moves too**, which it did not at first. A second base sits
after the first, so converting a `Thing *` to it has to move the address -
at the argument, the initialisation, the assignment, the return and the cast.
`Counted *c = &t;` gave a number with nothing to do with the object, and
compiled.

What made it safe to do in pieces is that py2bin's C checks all four: an
initialiser, an assignment, a `return` and an argument of the wrong pointer
type are each an error there, named with a line. So a conversion this misses
is a build that stops rather than a program that runs and is wrong. The one
thing that would have broken that is a *cast*, which silences the check - and
a cast to a base was exactly what the translator wrote. It writes the member
now, for a base that is not the first, and the cast only where the address
really is the same.

**And it can be polymorphic**, which was refused until recently. A virtual
call through a second base arrives with the address of the *subobject*, and
what the derived class wrote wants the whole object - so the table for that
base cannot name those functions directly. Each entry the derived class
provides is a small function that moves the pointer back and calls the real
one, which is what a C++ compiler emits there too. The offset comes out of
the C compiler, since C has no other way to say where a member sits.

**Four more, and one of them was recursion.** A `constexpr` function is
answered while translating now, so `int room[fact(4)];` is a declaration
rather than a complaint. Two things had to be right for that. The condition
of a `?:` is worked out *first* and only the arm it chooses is then worked
out - both arms and `n <= 1 ? 1 : n * fact(n - 1)` goes down for ever, since
the bottom is in the arm that is taken. And the signal for "a `sizeof` this
cannot answer" was the character `?`, which is also the first half of every
conditional, so every conditional was refused by the check meant for
`sizeof`.

`vector<int> v = {1, 2, 3};` is the container and three `push_back`s. C++
hands the braces to a constructor taking an `initializer_list`, which is a
view of an array the compiler laid out and is not a thing py2bin can write -
so the list becomes what it means. Only for a class that takes `push_back`;
a brace list on anything else is a struct being initialised, which is C.

`<bitset>` and `<iomanip>`, with the width, the fill and the precision kept
on the stream where the standard puts them. Adding them caught a mistake
made in the same hour: giving `operator<<` a width changed the `double` case
from `%g` to a fixed number of decimals, which would have printed `cout <<
1.5` as `1.500000`. C++ counts six *significant* digits, and `setprecision`
changes that same count.

It also found something py2bin's C does not do: `printf("%.*g", n, v)` -
precision taken from an argument rather than written in the format. The
header chooses between fixed formats instead, and `%*` is written down here
as missing rather than worked around quietly.

**A generic lambda is written once for each way it is called.** `[](auto v)`
is a member template, and this already wrote one copy where every call agreed
on the types. Where they did not it refused - which is most of why anyone
writes `auto` there. It writes one `operator()` for each distinct set now:
several members of one class, told apart by what they take, which is what a
member template compiles to anyway.

**`<variant>`**, as a tag and one member per alternative rather than as a
union - py2bin has no placement new, so every alternative exists and the tag
says which one means anything. `get<int>(v)` names an alternative by its
type, and a type is not a place until the list it belongs to is known, so the
place is read from where the variant was declared.

**`<chrono>`, over the one thing a program cannot work out for itself.** A
monotonic clock joins the vetted adapter ABI - `clock_gettime` where there is
one, and Windows already had its performance counter. Which of them a build
uses is decided in Python, where the target is known, rather than with an
`#ifdef`: the C++ translator runs before the preprocessor, so both branches
survived and it said, correctly, that there were two definitions of one
function. `CLOCK_MONOTONIC` is 6 on macOS and 1 on Linux, so the number is
written out per platform rather than assumed to be one number.

Three things it needed are not about time at all, and everything gets them:
`auto x = Clock::now()` - a static member called by its class's name, which
was neither a call on an object nor a plain one; `(b - a).count()` - a call
on an expression rather than on a name, where the receiver has to be worked
out before the member can be read off it; and `b - a` on two objects
answering what that class's `operator-` declares rather than what arithmetic
on two numbers would.

It is run on one machine of the six. The Windows and Linux clocks build and
have not executed, which is exactly the shape of the two worst mistakes on
this page.

**`printf("%*d")` takes its width from the argument in front of the value.**
What was not known while compiling was the number and only the number - the
padding loops have always worked out their counts while running. What made it
awkward is that the loop which pads a *number* fills a fixed frame buffer
backwards, and a count nobody wrote down has no bound that can be checked
against it.

So a width handed over does not touch that buffer at all: it pads the output,
which has no bound to check. Both pads are written every time, and each loop
stops at once when its count is not positive - which is how a *negative*
width argument comes out as C says it should, `-` and that width without its
sign, with no branch of its own. `%0*d` is still refused, and the reason is
the real one: the zeros go between the sign and the digits, and with the
width unknown the sign has been written by then.

Two things that fell out of writing it. `%*c` printed the padding and not the
character, because the loop that pads borrows the same one-byte scratch the
character had been put in; the character is stored after the padding now. And
the test that said `%*` was refused is now three tests that say what it does.

**py2bin emits one atomic instruction now, and the allocator uses it.**
`__py2bin_atomic_add(&word, n)` adds and answers what was there, in a step
nothing can see half of: `lock xadd` on x86-64, and on ARM64 the
`ldaxr`/`stlxr` retry pair rather than the ARMv8.1 `ldaddal`, so it runs on
every ARM64 machine py2bin targets and not only on recent ones.

The bump pointer moves with it, so two callers are handed two blocks where a
read and then a write handed them the same one. The reservation is claimed the
same way: whoever adds one and sees a zero does the mapping, and everyone else
waits for the end to be published, reading it atomically because that is the
only read this compiler promises anything about.

**The assembler found a bug the test could not.** The five ARM64 words were
written by hand from the manual. Four were right. The branch at the end of the
retry loop read back five instructions rather than three - into the middle of
the setup - and every test passed anyway, because `stlxr` succeeds on the
first try when nothing else is touching the word, so the retry is never taken
without contention. It would have failed the first time two threads actually
collided, which is the one situation the whole thing exists for.

Assembling the same five instructions with `clang` and comparing found it at
once. The test suite does that for both architectures now,
and separately checks the branch offset and the acquire and release bits;
where there is no assembler for an architecture it says so and skips, rather
than passing on nothing. The plain `ldxr`/`stxr` were wrong too: they order
nothing, and ARM64 does not order stores on its own, which is exactly what
the allocator leans on when one thread maps the arena and another waits.

**`<atomic>` and `<mutex>`, over those two instructions.** A load is an add of
nothing; a store is an exchange whose answer is dropped; a mutex is that
exchange in a loop, which is what a test-and-set lock is. The memory order a
program passes is accepted and ignored, and the header says why rather than
leaving it implied: both instructions are already sequentially consistent -
`lock` on x86-64, the acquiring and releasing pair on ARM64 - so every
operation is stronger than any order that can be asked for. A thread that
cannot take a lock spins rather than sleeping, because there is no way here to
ask the kernel to wait; that is written down too.

**A class template may be named without its arguments.** `std::lock_guard
lock(m);` is how C++17 writes one, and py2bin needs the arguments written down
because it writes a copy per set of them. They are worked out from the
constructor's parameters against the types of what is passed - the same
reading a function template's call already gets - and written down before the
copies are made.

**`&m` on a reference gave a dereference.** `p = &m;` inside a constructor
came out as `this->p = *m;`, the address asked for turned into the object.
The rule that makes `x = ref` into `x = *ref` - right, because the pointer is
how a reference is carried - ran after the `&` had been taken off, and once it
is off there is nothing left to tell the two apart. Its own guard already
excluded a leading `&`; it only had to run first.

**And then threads, in that order and not before.** `<thread>` was refused for
a while with the obstacle written out: the allocator was a bump pointer read
and written without an atomic, so two threads would have been handed the same
address, and every `std::string` and `new` is an allocation. Threads on that
would not have been slow or limited - they would have been quietly wrong.

So the atomic came first, then the allocator, then threads, and each was shown
to work before the next was written. Two threads sharing a counter answer
200000 with none lost. Two threads taking 8,000 blocks between them collide on
zero addresses and corrupt none of them. Only then a thread object.

It holds a handle and nothing else. What a thread *runs* is settled where it
is written: a platform starts a thread at a plain function taking one pointer,
and C++ starts one at anything callable, so a trampoline is written for each
callable - a function that takes the pointer, puts it back into the shape it
came from, and makes the call. One entry shape serves both platforms, because
POSIX wanting `void *(*)(void *)` and Windows wanting `DWORD (*)(LPVOID)` are
the same thing on x86-64 and ARM64: one pointer in the first register, an
answer in the first result register.

`std::thread(&Host::run, this)`, `std::thread(callable)`,
`std::thread(work)` on a plain function, assignment into a member,
`joinable`, `join` and `detach` all work, with `<mutex>` and `<atomic>`
beside them. So do the two questions every program using a thread asks:
`std::this_thread::get_id()` against `t.get_id()`, which is how the guard on
a `join` is written, and `sleep_for` / `sleep_until`, which is how a loop
paces itself. The identity is asked for by name rather than taken off the
handle, because on Windows those are two different things and comparing them
would have answered "not me" every time - which is the answer that turns the
guard into a deadlock. Several programs in the corpus start real threads.

Two of the three bugs that took the longest were not about threads at all.
`[] { }` was not read as a lambda, because the parameter list may be left out
and the pattern wanted the parentheses - and making them optional then made
`int room[2] { 1, 2 };` read as a lambda capturing `2`, which is why the
capture list now has to not follow something that can be indexed. And a method
body could not see an object declared outside every function: only free
functions knew about those, so `total.fetch_add(1)` inside a method - or
inside a lambda, which becomes one - was left as C++.

They are run on this machine, which is one of six. `pthread_create` is what
POSIX targets use and `CreateThread` is what Windows targets use; the second
has never executed. That is said here rather than left to be discovered,
because it is exactly the shape of both Windows mistakes on this page.

**`noexcept`, `alignof`, `<string_view>` and placement `new`.** The first is
taken off: py2bin has no unwinder, a function that throws is written out as a
`return` either way, and the promise changes nothing it emits. The second went
into the C front end rather than being worked out in the C++ - that is where
struct layout is known, so `_Alignof(struct S)` answers eight where `sizeof`
answers sixteen, and plain C gets it too.

`new (room) T(a)` is the one `new` that allocates nothing. Rather than declare
the placement operator - a free `operator new`, which this subset does not
parse - it is rewritten into what it means: the constructor run on that
address, which is what the standard's operator does anyway, its whole body
being "hand back the pointer you were given". The pass that hoists a temporary
had to be told about it as well: it knew `new T(args)` was already a
construction and not a temporary, and `new (room) T(args)` is the same thing
wearing a different hat.

**A move is a move where it can be one, and says so where it cannot.** `T &&o`
was not read at all. It is read as `T &o` now - both spellings arrive as the
same pointer here, and `std::move` is taken out just below, so there is one
candidate rather than two to choose between. A class with a move constructor
and no copy constructor gets exactly the move it asked for: the object moved
from comes back empty, as it should.

Telling `T &&o` from `a && b` is the question of whether the first word names
a type, and nothing else - the text is otherwise identical - so the pass runs
once the class names are known and asks.

A class with *both* is refused where it is declared. Once `std::move` is gone
the two take the same thing with nothing to tell them apart, and picking
whichever came first is a copy where a move was asked for, or a move where a
copy was - an object emptied that the program still meant to use. The message
says that; the one it used to get said to cast the argument, which no cast can
do.

**`&(c ? a : b)`** is an address C++ allows and C does not: a conditional is
an lvalue there where both arms are, and is only ever a value here. Both arms
have addresses though, and choosing between two addresses is the same choice
as taking the address of what was chosen, so the `&` goes to the arms.

**`struct Derived : Base { int c; };` did not compile at all.** A struct with
no methods was taken for C already and emitted exactly as written, so the `:`
reached the C compiler. A plain data struct that inherits is ordinary code and
none of them worked. It went unnoticed because it is loud rather than quiet -
and because nothing in the corpus happened to write one.

Two things were needed. A struct that names a base goes through the machinery
that lays one out, whether or not it declares anything of its own - C has no
spelling for a base. And a plain struct's *members* are read now even though
its body is still emitted as it was written: something deriving from it has to
know what names it brings, or `d.a` cannot become `d.__base.a`.

It was found by chasing something else. `typeid(B)` said `B` was not
polymorphic, which was strange enough to look into.

**`typeid`, from the table the object already carries.** One table exists per
class, the program is one translation unit, and two objects share a table
exactly when they are the same class - which is the fact `dynamic_cast` is
answered from too. `typeid(a) == typeid(b)` and `typeid(a).name()` work; a
`typeid` standing on its own is refused, because what C++ hands back there is
an object with an ordering and a table pointer is not that.

**A class inside a class template** takes the template's parameters with it
when it is lifted out - `struct Inner { T v; };` has no `T` anywhere else -
and every mention of it says which arguments are meant: inside the template
its own, outside whatever the use spelled.

**`<random>`** is the Mersenne Twister, not something that merely looks
random. Seeded with 5489 it answers 3499211612, 581869302, 3890346734, which
is what every other implementation answers, and is the property a program
using it for a repeatable run depends on.

**The diamond, which was the one thing left undone.** Two paths to one
`virtual` base is what the word is *for*: C++ gives it a single shared
subobject, where this had been laying a base out as a member of whatever
derives from it - and a member cannot be in two places. It was refused for a
while, and the refusal said what it would take. It took that.

A base inherited `virtual` is held by address rather than embedded, and the
complete object keeps the storage everything points at. What made this small
enough to write is the spelling of the path to it: `__vbase_A[0]`. Every pass
here reaches a base by naming the way there and then taking its address, and
`&o.__vbase_A[0]` *is* `o.__vbase_A` - so all of them kept working with no
change at all.

A class with a shared base gets two constructors, the way a real C++ ABI
writes them: a complete-object one that points at its own storage, builds the
shared base there and hands off, and a sub-object one that assumes it already
exists. Which of the two a site wants is decided in exactly one place, and
the complete one keeps the name every call site already spells - so nothing
else had to learn about any of this. The shared base gets a table of its own
whose entries move the pointer back, the same machinery a second base wanted.

Three things that were not about diamonds at all fell out of writing it. A
member of a *second* base had never been reachable by its bare name: the
reader counted one `__base.` per level along the first chain and never looked
at the others. The final overrider was looked for down that same first chain,
so `struct D : B, C` where only `C` declares the method resolved to the one
`D` was overriding rather than to the override. And a virtual call passed the
receiver where the table expected the class that declared the slot - which
had always worked only because that class had always been at offset zero.

**A COM interface that would not compile, and a calling convention that was
quietly wrong.** Reported from a real build: a program deriving from
`IXMLDOMNode` stopped, because `MIDL_INTERFACE("...") IXMLDOMNode : public
IDispatch` was not seen as a class at all. Those spellings are defined for
the *C* that comes out of this, and that stage runs after the C++ one - so
the translator never saw the `struct`. It writes them out itself now, reading
the same table out of py2bin's own `<rpcndr.h>` rather than keeping a second
copy to drift. `IDispatch` did not exist either, and now does: its four
methods in COM's order, which *is* the layout, beside `DISPPARAMS`,
`EXCEPINFO` and the rest.

What that uncovered was worse than what was reported. `IDispatch::Invoke`
takes eight arguments and an object, and a call through a table with that
many was refused on arm64 - the direct path already passed everything past
the eighth in memory, and the indirect one had never learned to. On x86-64 it
was not refused. It was wrong: the argument area was given back *before* the
call, so everything passed on the stack reached the callee as whatever lay
below the stack pointer. Six or fewer arguments have nothing there to lose,
which is why nothing had ever shown it - but Windows x64 hands only four in
registers, so on that target every virtual call with five or more arguments
had been answering with rubbish.

**A sixth round, five more, and a rule about ownership.** A `vector<T>` had
no destructor at all and `clear()` only set the count to zero, so a container
of objects let every one of them go without running one. Fixing it needed a
small piece of the language first: `items[i].~T()` is the only way a
container can name its element's destructor while the element type is still a
template parameter, and three passes had to learn that `~C()` is not a `C`
being built.

Giving it one had two consequences worth stating. A `vector<Shape *>` writes
`~Shape *()`, which does nothing - what a container holds is the pointer, and
freeing what it points at is not its business. And returning a `vector` by
value started being refused, because a local with a destructor cannot be
handed back without a move. Forcing it through would be worse than refusing:
the caller's copy points at the same elements, so destroying them on the way
out hands back something already taken apart. So the rule is the one a move
implements - **an object being handed back is not taken apart on the way
out**, because what it holds now belongs to the caller.

`f('a')` called the overload taking a `double` where one taking an `int` was
there: a `char` reaches both, nothing ranked them, and the tie went to
whichever was declared first. C++ ranks an exact match above a promotion and
a promotion above a conversion between families, and both resolvers do now.
A thread can be given arguments, packed into a small class the `new`
machinery already knows how to build. A `const int &` parameter given a `7`
gets the temporary C++ would have made for it.

And one of the round-five fixes was wrong in a way only this round found: a
label written straight after a nested block was not recognised, so the jump
that skips past an exception handler was taken for one leaving the scope, and
everything the scope held was destroyed on the way past.

**A fifth round, and seven more.** With the list empty, fourteen more
programs were written against parts of the language the earlier rounds had
not aimed at. Seven of them found something, which is the answer to what an
empty list is worth: it was empty because nobody was still looking.

The one that mattered was arithmetic. `a + b * c` on a class came out as
`(a + b) * c` - a wrong answer, printed without complaint. The passes that
write an overloaded operator out take one symbol at a time, so the order they
take them in *is* the precedence; they were sorted by the length of the
symbol, and the one that hoists them looped over the variables outside and
the symbols inside, which threw away even that. Both are ordered by how
tightly each binds now.

A `goto` out of a scope ran no destructors: the pass that places them knew
about `return` and about the jumps the exception pass writes, and a jump a
*program* wrote leaves exactly as much. `break` and `continue` take their
scope apart too now. `const struct P *items` named a `P` that nothing could
see, because the reader took the first word as the type and found `const`. A
reference member came out with `&slot` as its name, so nothing matched a use
of it. A callable put into a container *slot* was not seen going in. And a
lambda that captured what another lambda answered got the type nothing is,
because the classes being made are not in the text until the whole pass is
finished.

Two of the fixes bit back before the round was over, which is what the corpus
is for: taking the parentheses off `(a + b)` also took them off `(this)` in
an argument list and off `dynamic_cast<D*>(b)`, and a search-and-replace over
the `<sstream>` text turned `ostringstream` into `oistringstream`.

**Then the gaps were closed on purpose, one at a time.** Four rounds of
probing had left a list: eight things that refused with a message rather than
compiling. Each turned out to be smaller than the refusal made it sound, and
several were one bug wearing a disguise.

`std::map` had no `insert`. `std::istringstream` did not exist, so a program
could build a string and had no way to take one apart. A pointer to a member
function is a pointer to a function whose first argument is the object -
which is what a method already is here, once it has been taken apart - so
`&C::get` is that function's name and `(c.*m)()` is a call through it.
`make(9)->v` was not the smart pointer's fault at all: `*__ret = temp` on a
class with an `operator=` left the `*` standing in front of the call it
built, and dereferenced what the operator answered one time too many.

`X::one().m()` - the singleton - was three bugs stacked. A static member that
answers a reference was not on the list of things whose result needs a name.
The pass that gives it one then found the call again inside the declaration it
had just written, and hoisted it out of itself sixty-four times. And a static
member is written out the way a method is, so the pass that dereferences a
method's reference return reached it too, and both of them did it.

A template that recurses - `Chain<N - 1>` - was substituted textually, so it
became `Chain<3 - 1>` and then `Chain<3 - 1 - 1>`: a different name every
round, which is why it never reached the copy written to end it. Folding a
non-type argument to the number it is stops that, and a chain of
`static const int`s that ask each other is folded the same way. A member
template inside a class *template* was skipped while the class was still a
pattern, quite rightly, and then never looked at again.

Four more came out of fixing those. `std::string s; s = "a";` had never
worked - there was no `operator=`, and adding one sent string-to-string
assignment into it as well. What C++ does is build a temporary and assign
that, so that is what is written now, and the pass that hoists temporaries
takes it from there. Two passes each numbered their temporaries from one, and
two of them in a scope is a redeclaration. A subscript on the left of an
assignment had no type at all, because the pass that reads one looks in the
class body and the bodies had been taken apart by then. And the first cut of
the conversion above read the type of an *expression*, which is exactly where
deduction is weakest: it turned `c = c / L"third";` into a `path` built from a
`path`, which is more than one constructor. It reads a literal or a name now,
and nothing else.

**Another twelve probes, another five things.** A delegating constructor -
`P() : P(1, 2) {}` - was read as a member initialiser and came out as
`this->P = 1, 2;`. The name in an initialiser list is the base, or a member,
or, if it is the class's own, the other constructor being asked to do the
work; only the first two were known.

`static_assert` had to be asked twice. Inside a template it asks about a type
that does not exist yet, so up front there is nothing to answer with - and
left standing it was read as a member with parentheses, which is to say a
constructor. It is asked again once the copies are written, and one still
unanswerable is dropped rather than misread. Dropping a check never changes
what a correct program does; it only fails to catch an incorrect one, and
that is the whole of the cost.

`(int)!a` did not see the `!`. The guard in front of a prefix operator exists
because `a * p` is a multiplication and `f(x) - a` is a subtraction, so what
comes before decides - but `!` is never a two-operand operator, and nothing in
front of it can make it one. One rule for all four symbols meant a cast in
front of `!` hid it entirely.

An alias template - `template <class T> using Row = std::vector<T>;` - writes
out no code of its own: it is a name for a spelling with holes in it. Every
use is filled in and the alias goes, which is what it means. And
`string::rfind`, which was simply absent.

**A `const` and a non-`const` member of one name** - `int &at(int)` beside
`const int &at(int) const` - is how every container is written, and the two
could not be told apart: C++ picks between them by whether the object is
const, and nothing here knows that about an object.

Split on evidence rather than guessed at. Where the two bodies are the same
text - which is what an accessor pair is - one of them is enough and the other
goes. Where they differ, the program is relying on the choice being made, and
it is refused with that as the reason instead of being handed whichever came
first.

**A class template's static member** - `template <class T> int
Counter<T>::made = 0;` - is one definition in C++ and needs to be one object
per copy here. The value goes where the member is declared, so it rides along
with every copy: the same thing arrived at from the other side.

That uncovered a second one underneath. `made++` written inside the
constructor stayed unqualified, because the rule that qualifies a bare static
name only fires where exactly one class has a member of that name - and two
copies of one template always both do. It is qualified by the class whose body
it is written in now, which is known where it is read.

**A standard C++ header py2bin does not implement still says so.** One
spelled the way only a standard header is, that py2bin does not ship and that
no `--include` directory holds, is refused by name with the list of the ones
it does - rather than fetching a real standard library's copy and failing
four thousand lines inside it about something that is not the reason. Your
own copy under `--include` still wins.

**A header that chooses a branch is preprocessed before it is translated.**
The C++ translator runs before the preprocessor and has no `#if`, so pasting
one in meant translating both branches - and the branch meant for C is
written in shapes that mean something else in C++. Leaving it to the
preprocessor instead took the *C* branch, and a program calling an interface
the C++ way - `view->Navigate(url)`, which is how one is written - was told
the struct had no such member.

So the preprocessor runs first for that header alone, with `__cplusplus`
defined, and hands the translator the one branch a C++ compiler would have
been given. Both spellings of the vendor's header work now:

```cpp
ICoreWebView2 *view = ...;
view->Navigate(L"https://example.com");   // slot 5, and the code loads 0x28
```

What that branch carries with it is split in two. The headers that declare
COM interfaces stay in it, because the translator is about to read
`struct ICoreWebView2 : public IUnknown` and a base it cannot see is a base it
cannot lay out; those are reported, so the run that reads the rest of the
program leaves them alone. The rest are plain C - types and prototypes - and
are left to that run entirely, which reads them at the top where it puts
every directive. That is the order they have to be in: `<shellapi.h>` asks
for `HINSTANCE`, and the answer has to be above it.

**A guard is no answer here**, which is worth knowing before reaching for
one: the translator moves every directive to the top of the file it emits, so
a `#ifndef` written around a *declaration* ends up above the thing it was
meant to guard and guards nothing. An `#include` is a directive all through
and survives that move intact, which is why py2bin's own `<unknwn.h>` asks
`<wtypes.h>` for `HRESULT` and `GUID` rather than writing them out again.

**`_mingw.h` is py2bin's own too**, and for a reason worth stating: it is the
one file in the mingw-w64 set that does not exist. Every header in that set
opens with `#include <_mingw.h>`, and what a fetch finds is `_mingw.h.in` -
the template a configure step fills in. What it holds is a description of the
compiler reading it, which extensions it has and how it spells an attribute,
so py2bin is the one that knows the answers. Nearly all of them are nothing,
which is how a compiler without an extension has always been told about it.

**Windows is LLP64, and py2bin now is too on that target.** `long` is four
bytes on Windows and eight everywhere else; py2bin was LP64 on all six, on
the stated reasoning that it shared no layout with a platform C library. That
was true while it compiled nobody's headers but its own and stopped being
true the day it compiled a vendor's. `FORMATETC` holds a `LONG`, and eight
bytes where the platform has four moves every member after it and makes the
struct the wrong size to hand to anything. `size_t` and the pointer-width
integers stay eight bytes there, which is why they are named rather than left
to whatever `long` turned out to be.

**Anonymous struct and union members work**, which C11 has and the SDK uses
throughout: `STGMEDIUM` holds an unnamed union of handles and reaches into it
without naming it. The member is laid out so its size and alignment count,
and looked through so its members are the enclosing struct's.

**`Callback<I>(lambda)` is written out as the class it is.** WRL's helper
builds a COM object around a closure: a reference count, the three `IUnknown`
methods, and the interface's own method forwarding to the body. The vendor's
is a template whose machinery this subset does not have; its *result* is an
ordinary class, and that is what py2bin emits - one per callback, deriving
from the interface, with the lambda's body as the method and the enclosing
object carried in a member.

Innermost first, which matters as soon as there is more than one: a callback
is usually written inside another, and `this` in each means the object the
body *around* it was written in. Taken from the outside in, the outer pass
would already have turned that into its own member and the inner one would
have carried the wrong object.

**Windows starts a desktop program at `wWinMain`, and C starts one at
`main`.** The wrapper between them is written in C, below the entry point it
calls, because there is no C runtime here to link that would do it - the four
things `wWinMain` is handed are all things the program could have asked the
kernel for. The image is marked as a desktop one too, so no console opens in
front of the window.

**`FORMATETC`, `STGMEDIUM`, `DVTARGETDEVICE` and `STATDATA`** are py2bin's
own, transcribed from the published set rather than written from memory - and
every size and offset checked against the same fields computed at the widths
Windows gives them. 32, 24, 16 and 56 bytes, on both Windows targets.

**What py2bin's own headers define is a default, not a claim.** `S_OK` is
`((HRESULT)0)` here and `((HRESULT)0x00000000)` in the set a fetch brings
down, and neither is wrong - so a real header may redefine what py2bin
supplied, and only two definitions that are both somebody else's still clash.
And where a fetched `winerror.h` is on the path, py2bin's `<windows.h>` takes
it, because a set that has one relies on that order: `<urlmon.h>` writes
`#ifndef E_PENDING` around its own spelling, which only does its job if the
real one has been read already.

A DLL somebody else wrote is reached one of two ways. `LoadLibraryW`,
`GetProcAddress` and `FreeLibrary` are all there, which asks for the entry
point by name at run time and lets a program carry on without it. Where the
program calls the vendor's function directly - as everything written against
an SDK does - **`--auto-fetch` works the library out on its own.** A function
the program calls and nothing defines was declared by a header; that header
came out of a package; that package ships the library too, and a library says
what it exports. So py2bin reads the export tables of what it downloaded and
takes the one that has the name, which is an answer that is either right or
absent rather than a guess:

```
Nothing here defines CreateCoreWebView2EnvironmentWithOptions. Looking for the library it is in.
CreateCoreWebView2EnvironmentWithOptions is exported by WebView2Loader.dll, which came with it
```

`--library WebView2Loader.dll` names it outright where that is wanted - where
the header was supplied by hand, say, so there is no package to look in - the
way a build with a linker names an import library:

```bash
py2bin cc main.cpp webview.cpp -I vendor --library WebView2Loader.dll \
  --target windows-x86_64 -o app.exe
```

Every function the program declares and never defines is then an import from
that library, with the shape of the call read off the prototype the program
wrote - which is what a linker reads out of a `.lib`. `NAME:one,two` claims
only the symbols named, for a program calling into two components. py2bin
knows the library behind every function it vets and does not guess at one it
has never seen, so this is asked for rather than assumed: an image naming a
DLL will not start on a machine without it.

**And the library itself is put beside the binary.** A component ships two
things: the header, to compile against, and the library, to run against.
`--auto-fetch` already brings the header down; the same package holds the
library, so the one matching the target's architecture is written next to the
executable. What comes out of `dist/` is a program that starts, rather than
one that needs a component installed by hand - which matters most on the
machine that cannot install anything, and is the one it was written for.

Each is an ordinary import the loader binds, the same mechanism a
program driving CPython already uses, so calling one still needs no toolchain.
A name it does not declare is a name the compiler reports, rather than one
that compiles and fails to resolve; and on a target that is not Windows the
header says so instead of letting the program build against declarations that
cannot bind.

**Two ways that carrying went silently wrong**, both found by building a real
project rather than a test. A build that is wrong about what it carries says
nothing: it reports success, and what fails is the program, later, on somebody
else's machine.

*A library named without its suffix was not carried.* `--library
WebView2Loader` is how the component names itself and how a `CMakeLists.txt`
asks for it - `find_library(NAMES WebView2LoaderStatic WebView2Loader)`. The
step that resolves symbols took the bare name; the step that puts the file
beside the program wanted `.dll` and skipped it without a word. So the build
succeeded, the symbols bound, and the program could not start, because the
library it loads at run time was not there. A bare name is given the suffix
its target spells - `.dll`, `.dylib`, `.so`.

*A source directory named relatively was never looked above.* The finder that
reads what a program opens walks one level up from the sources, because
`src/main.cpp` naming `web` means `../web` nearly every time. `build.py
src/main.cpp` hands it `src` - and `Path("src").parent` is `Path(".")`, whose
parent is itself, so the walk stopped on its first step and the directory
above was never searched. Handed an absolute path the same finder had always
worked, which is why nothing caught it: the build carried nothing, said
nothing, and produced a program with no pages to show. The directory is
resolved before anything walks up from it.

**And so are its pieces.** The SDK splits `<windows.h>` across a dozen files,
and a program is as likely to include one of those - `winnt.h`, `windef.h`,
`basetsd.h`, `winbase.h`, `winuser.h`, `minwindef.h`, `minwinbase.h` - as the
whole. Each of those names is py2bin's own `<windows.h>`, entered once however
many of them a program asks for.

Fetching them instead does not work, and it is worth saying why rather than
leaving it to be found. The published sets are written for a compiler that is
GCC or MSVC, and they check. Wine's `winnt.h` runs nine branches looking for
one of those two paired with an architecture:

```
winnt.h:2638: #error You must define NtCurrentTeb() for your architecture
```

Every branch that would have matched needs something no branch could give:
inline assembly reading `gs:0x30`, a register variable pinned to `x18`, or an
MSVC intrinsic behind `#pragma intrinsic`. py2bin is neither of those
compilers and does not claim to be one, so it brings its own header - the same
answer, and for the same reason, as the COM headers above.

A fetch does not bring one of these along either, and that mattered more than
it sounds: `--auto-fetch` takes the closure over what a header includes, so
fetching anything from a Windows set once left that set's `winnt.h` sitting in
`.py2bin-headers/`. An include directory is searched before a built-in, so
py2bin's own was shadowed by a copy that cannot compile here - for every build
afterwards, which is how a build that had been fixed came back with the same
error. Now a header py2bin ships is never taken along, never taken from that
cache directory even if an older run left one there, and asking for one
outright says so rather than downloading it. A header you name yourself with
`-I` is your own choice and still wins.

**`inline` is accepted and ignored**, along with `__inline` and
`__forceinline`. py2bin decides for itself whether a call is a real call or an
inlined body, so the specifier says nothing to it - but refusing it stopped
every real header at its first small function, since `static inline` is how a
platform header writes one.

**The platform macros are defined**, which they were not before: `_WIN32`,
`_WIN64`, `__APPLE__`, `__linux__`, `__unix__`, `__x86_64__`, `__aarch64__`,
`_M_X64`, `_M_ARM64`. A file that picks its headers with `#ifdef _WIN32` took
the wrong branch on every target until these existed, and the failure was a
missing header rather than anything that pointed at the cause. **C++ is translated to C** rather than compiled:
classes, inheritance, `virtual`, references, templates, overloading, `new`,
exceptions, and py2bin's own `<string>`, `<vector>` and `<iostream>` - see
[C++, translated to C](#c-translated-to-c).

### A program that is not all one language

An application is often Python, some C, and a folder of html/css/js. All three
go into one artifact through `compile-capi` - the tier that produces real
machine code, not an interpreter shipped beside your source:

```sh
py2bin compile-capi app.py --native native --include web \
       --app --name App --onefile --embed-python -o App.app
```

- **`--native PATH`** compiles the C *for the same target as the Python* and
  puts the executable beside it. PATH is the `.c` holding the `main`, or a
  directory holding it; every other `.c` beside it is compiled in, and an
  `include/` directory is searched for headers. Compiled here rather than
  accepted already built, because nothing about a finished executable says
  which machine it was for - and a helper built for the build machine, dropped
  into a Windows bundle, is the failure worth preventing.
- **`--include PATH`** carries a file or directory as it is. Web assets are
  not "supported" so much as *carried*: they are data, and a bundle is a
  filesystem.

`build.py` and `py2bin make` need none of that typed. A `native/` directory
holding a `.c` with a `main` is compiled, and the files the program opens are
found by reading it and carried. Answer the three questions
and the mixture comes out as one file.

**The C and the Python do not merge into one image.** py2bin has no linker, so
the C is a separate executable inside the bundle and the Python reaches it the
ordinary way - `subprocess`, or `ctypes` for a shared library. What is in one
file is the *delivery*, not the linkage.

One limit of the C compiler is worth knowing before leaning on this: it ships
its own standard headers and has no system include path, so `#include
<stdio.h>` gets py2bin's copy and there is no `#include <sys/socket.h>` to be
had. `<stdlib.h>` brings a real `malloc`, written in C on top of one primitive
the compiler provides, so it can be read rather than taken on trust; it is an
arena, and `free` keeps its promise not to touch what you hand it.

**Text is UTF-8, and the wide literals mean what the platform means.** A
character above 127 written in a source file goes into a plain literal as the
UTF-8 it already was. `L"..."` becomes `wchar_t`, which is four bytes on
POSIX and two on Windows - so a character outside the basic plane becomes a
surrogate pair there, which is what makes Windows' `wchar_t` different rather
than merely narrower. `u"..."` and `U"..."` are UTF-16 and UTF-32 whatever
the target, `u8"..."` is UTF-8, and `\xFF` still names the byte while
`\u00ff` names the character.

### C++, translated to C

py2bin has a C compiler and no C++ one. What it has instead is what the first
C++ compiler was: a **translator**. A class becomes a struct, a member
function becomes a free function whose first parameter is the object, a
constructor initialises one in place. Nothing downstream knows C++ happened —
the C that comes out is compiled by the same backend that compiles C, and
cross-builds to all six targets the same way.

```sh
py2bin cc main.cpp stack.cpp -o app
```

**What goes through.** Classes and structs with data members and member
functions, written in the class or out of it as `Type Class::name`;
constructors and destructors, including destructors at every exit from a
scope and at every `return` inside one; `this`, written or implicit; calls
through an object, a pointer, an array element or `this`; single inheritance,
with the base embedded first so a pointer to the derived object is a pointer
to the base one.

Beyond that, each of these is something a C++ compiler turns into C-shaped
code before it emits anything, which is where they are done here:

| | how |
|---|---|
| **Overloading** | by how many arguments a call passes, and by their types where that is not enough. `show(1)` and `show("a")` become `show__1__int` and `show__1__char_p` |
| **`virtual`** | a pointer to a table of the object's own functions, installed by its constructor. Derived tables keep the base's slot order |
| **References** | a pointer with the dereference written out; call sites take the address |
| **`new` / `delete`** | malloc from `<stdlib.h>`, then the constructor. `new T[n]` records the count in front of the block so `delete[]` can destroy every element |
| **Templates** | one copy per set of arguments used, named after them — `Box__int`, not a hash. Arguments a call does not spell out are deduced from literals and from declarations in view. A member written outside its class (`template<typename T> T Box<T>::get()`) is folded back into it; `template<>` is one copy written by hand and goes straight in under the name the expander would have used; a member template is expanded from its call sites |
| **Namespaces** | flattened. One translation unit, no linker, so scoping is the whole of what a namespace can mean here |
| **Operators** | `a + b` becomes the call the class declared for it, including a value return through a hidden pointer. The right side is an operand, not just a name: `a += " x"` and `a + f(1)` work too. Unary ones as well — `*p`, `!p`, `-v`, `p->m()`, `++c` and `c++` — each told from the two-operand spelling by taking no parameter, which is the only thing that says |
| **Exceptions** | a flag and a return, tested by the caller immediately after the call. `try`/`catch` becomes a jump to a label. A thrown object is copied to the heap so it outlives the frame |
| **Lambdas** | a class with a call operator and a member per capture — which is what the standard says one *is*. `auto` is how one is held directly, because the class's name is generated; `std::function` holds one too, and copies it. `[x]` copies, `[&x]` holds the address and every use follows it, `[this]` holds the enclosing object and bare member names go through it, `[=]`/`[&]` capture what the body uses — including the object, the same rule C++ applies — and `[v = n * 2]` is a member initialised from an expression the scope has no name for. `[](auto a, auto b)` is a member template in C++; here the types are read from the calls, and calls that disagree are refused rather than compiled once and run for both. A lambda written inside another is expanded first, so what the outer one returns can be read: `auto add5 = outer(5);` holds a closure a closure made |
| **Plain structs** | a `struct` with no methods is C already and is emitted exactly as written — but py2bin's C can neither pass nor answer one in a register, so `Point add(Point a, Point b)` gets the same treatment a class does: passed by address and copied on entry, answered through the pointer the caller provides |
| **`dynamic_cast`** | answered from the table the object carries. py2bin has no linker, so a translation unit is the whole program and there is no class it has not seen: an object is a `D` if its table is D's own or belongs to something derived from D. A cast that fails answers null |
| **The rest of it** | enums (plain, scoped, and with an underlying type named), unions, bitfields, `static` data members, member functions and block-scope statics, objects at file scope with or without constructor arguments, nested classes, nested namespaces (`namespace a::b`), member typedefs (`vector<int>::iterator`), range-`for` (over a container, over a plain array, and by reference), member initialiser lists (including a member of class type, built with what the list gave it), default member initialisers (`int n = 7;`), `= default` and `= delete`, `final` and `override`, default arguments, named casts, `explicit`, function-pointer members, `auto`, `using X = Y`, aggregate and braced initialisers, arrays of objects built from a brace list, `bool`/`true`/`false`/`nullptr`, forward declarations, members defined outside their class, prototypes in headers, and free functions that return a class by value |
| **`operator()`** | a call on an object, so `std::sort(v.begin(), v.end(), cmp)` takes a lambda or a function object alike |

**Standard headers**, each written in py2bin's own C++ subset and put
through the same translator as your code — so they are readable, and they are
not special cases in the compiler:

* `<string>` — a fixed-capacity string with `assign`, `size`, `c_str`,
  `append`, `substr`, `find`, `npos`, `push_back`, `operator+`, `operator+=`,
  `operator[]`, comparison, and the free `to_string` and `stoi`.
* `<vector>` — a template, so one concrete class per element type, with
  `push_back`, `pop_back`, `erase`, `insert`, `assign`, `resize`, `reserve`,
  `at`, `front`, `back`, `data`, `begin`/`end` and `iterator`. It grows by
  doubling and the old block stays where it is, because the heap under it is
  an arena that does not reclaim; pretending otherwise would be the dishonest
  part, not the leak. A `vector<vector<int>>` works, and so does `g[0][1]`.
* `<map>` and `<unordered_map>` — entries in one array, so an iterator is a
  pointer to one and `it->first` is an ordinary member read. `find`, `count`,
  `contains`, `at`, `erase`, `insert`, `operator[]`, `begin`/`end`, and `pair`
  and `make_pair` alongside them so a program that includes only this one has
  what `insert` takes. Entries are kept in key order, which is what walking a
  map means: they were kept in insertion order once, and the argument for it
  was that a red-black tree is a performance question. Order is not - C++ says
  an iterator visits the keys in order, and kept as they arrived a program
  that walked one printed a different answer with nothing to say so. It still
  searches from the front, which a tree would not: a program holding thousands
  of keys will notice, and one holding dozens will not.
* `<set>` and `<unordered_set>` — the same shape with nothing on the other
  side, and in order for the same reason.
* `<memory>` — `unique_ptr` (which frees what it holds when it goes) and
  `shared_ptr`, with `get`, `release`, `reset`, `operator->` and `operator*`.
  Not move-only and not reference counted: this subset has neither move
  semantics nor atomics, so what is here is the ownership and not the
  machinery C++ uses to enforce it.
* `<sstream>` — `ostringstream` with one `operator<<` per type it can write,
  and `str()`. One further class reads *and* writes a string, and is emitted
  twice, under `istringstream` and under `stringstream`: C++ has three of
  these and the third does both, and a typedef onto another class is not
  something this translator resolves - so what is repeated is the text and
  not the name. `stringstream` had been a name for the *output* one, so a
  program that wrote to one and then read it back was asking an object with
  no `>>` at all. It reads with one `operator>>` per type -
  `int`, `long`, `double` including a fraction and an exponent, `char` and a
  word into a `string` - plus `getline`, `eof`, `fail`, and the conversion to
  bool that makes `while (in >> n)` end. The number parsing is written out by
  hand rather than handed to `scanf`, because py2bin's printf reads its format
  at compile time and what is wanted here is a position that moves.
* `<array>` — `array<T, N>` is N elements and nothing else: the storage is
  the object, so `sizeof` answers what C++ says and there is nothing
  allocated behind it. No constructor, so the braces a program writes on one
  are an aggregate's and mean what they mean in C.
* `<iostream>` — `cout` with one `operator<<` per type it can print, each
  handing the stream back so the next `<<` in the chain has something to be
  called on.
* `<algorithm>` — `sort` (a heapsort: no recursion, no scratch memory),
  `find`, `count`, `fill`, `reverse`, `min`/`max`, `min_element`/`max_element`,
  `swap`. Templates over pointers, which is what a contiguous iterator is, so
  they work on a `vector` and on a plain array alike.
* `<stdexcept>` — `exception` and the four that derive from it, each carrying
  a message and answering `what()`.
* `<filesystem>` — `path` (`filename`, `stem`, `extension`, `parent_path`,
  `operator/`) plus `exists`, `is_directory`, `is_regular_file`, `file_size`,
  `create_directory`, `remove`, `rename`. The `path` half is string work; the
  questions that depend on the platform live in a C header, because `#ifdef`
  is read by the C preprocessor and the C++ translator runs before it.
  `directory_iterator` is *not* there: reading a directory means `getdents`
  on Linux, `getdirentries` on macOS and `FindFirstFile` on Windows, each
  with a struct laid out differently per architecture - and a struct read
  wrong gives plausible answers.
* `<fstream>` — `ifstream`, `ofstream` and `fstream`, straight over the file
  system calls rather than through py2bin's 255-character string, since a
  file read into one would have been cut without a word. `fstream` is the one
  that opens for both at once: `ios::in | ios::out` keeps what is there and
  does not create the file, which is how a program fills one in at an offset.
  It has one position, not the separate read and write cursors C++ describes.
* `<functional>` — `less`, `greater`, `plus`, `equal_to` and the rest of the
  comparison and arithmetic objects, which are small classes with a call
  operator. `std::function<int(int)>` becomes a class that holds any of them,
  built the way `dynamic_cast` is answered: py2bin has no linker, so a
  translation unit is the whole program, and every callable that is ever put
  into one of these is in front of it while it translates. So the class has a
  member per callable and a tag saying which is live, and the call is a
  comparison and a direct call — no thunk, no `void *`. It gives what an
  indirect call cannot: the closure is *copied* into the object, so one held
  as a member outlives the scope its lambda was written in, which is the whole
  reason a program stores one. A variable, a member, a parameter, an element
  of a `vector`, reassigned from a lambda to a function and back, and `if (cb)`
  before calling it — those all work; C++'s conversion to `bool` has no
  spelling here, so `if (cb)` and `if (!cb)` are read as what they mean.
* `<unknwn.h>` — COM's root interface, because nobody publishes one. Every
  open implementation of the Windows API generates `unknwn.h`, `wtypes.h`,
  `objidl.h` and the rest from an `.idl` at build time, and the vendor's own
  set ships inside a toolchain: there is no file to fetch, from any of them.
  So py2bin writes it. What COM *is* is a struct whose first member points at
  a table of function pointers — which is exactly how py2bin lays out a class
  with virtual methods — so the header says that in C++, and a program
  declares an interface by deriving from `IUnknown` the way a generated header
  does. `HRESULT`, `GUID`/`IID`/`CLSID`, `S_OK`, `SUCCEEDED`/`FAILED` come
  with it; `<wtypes.h>`, `<rpcndr.h>` and `<objbase.h>` are there for the C
  side, with the `MIDL_INTERFACE`/`STDMETHODCALLTYPE` spellings a generated
  header uses. An interface, an implementation of it, and a call through an
  interface pointer build for all six targets with nothing underneath but
  py2bin.
* `<utility>` (`pair`), `<numeric>` (`accumulate`), and `<cassert>`,
  `<climits>`, `<cfloat>`, `<cctype>`, `<cstdio>`, `<cstdlib>`, `<cstring>`,
  `<cmath>`, `<cstdint>` as names for the C headers underneath.

**Yours wins.** All of those are the fallback, not the answer: a directory
named with `--include` is searched first, so a project that keeps its own
`vector` — or points at an SDK holding a header of a name py2bin also has —
is compiled against the file on disk, either spelling of the include. py2bin
reached for its own copy first once, and a program was built against
different macros and a different layout with nothing said about it. What is
still py2bin's own is the includes written *inside* these headers: `<bitset>`
is built on py2bin's `<string>` and keeps getting that one, so overriding a
header does not take the rest of them apart. A real standard library gets
that for free by including reserved names nobody writes; these are spelled
the way your program spells them and cannot.

```cpp
#include <iostream>
int main() { std::cout << "Hello, world!" << std::endl; return 0; }
```

**What it will not do.** No unwinder, so exception propagation is written out
in the C and a call that can throw is given a statement of its own — which
means one behind `&&`, `||` or `?:`, or in a loop's header, is refused with
the reason rather than moved to where it would run at the wrong time. An
exception reaching the end of `main` aborts in C++; there is no way to raise a
signal here, so the program exits with a status of its own instead. A bare
`throw;` inside a `catch` rethrows what is in flight, and a `try` inside a
`try` nests the way C++ says. Multiple
inheritance and the rest of RTTI (`typeid`, `type_info`) are not implemented;
`dynamic_cast` is, because the table the object already carries answers it. Two overloads that
differ only in types py2bin cannot read are refused rather than guessed at.

**What a build reads.** Nothing off the machine it runs on. Compiling a C or
a C++ program opens the program's own files, py2bin's own source, and the
interpreter running the build — and no third thing. There is no system include
path, no host library is opened to read a symbol out of it, and no toolchain
is looked for. A test says so the only way
it can be said honestly: it watches every file-opening call while a build runs
and compares what was touched against those three places, so a convenience
fallback added later fails a test rather than the next machine.

The names that *do* appear in the output — `/usr/lib/libSystem.B.dylib`,
`/lib64/ld-linux-x86-64.so.2`, `KERNEL32.dll` — are written into the artifact,
never read during the build. They name the target's own loader, which is what
being a native executable for that target means, and they are the same names
whichever machine did the building.

**What it costs.** Translating C++ is the long pole, and it used to grow with
the square of the program: reading brace depth counted from the first
character each time it was asked, and the scan for which functions take a base
pointer walked every definition once per method body. On a program of 320
classes that was 8.9 seconds of CPU; it is 2.1 now, and the same three sweeps
agree with `clang++` either way.

**How it is checked.** One command, three questions:

```sh
tools/cpp_sweep.sh
```

The corpus the sweep runs over - a thousand programs and the several-file
projects - is kept with the development tree and is not part of this
repository; what is here is the script, and `check` below, which asks the
same questions of your own program.

*Meaning*: every program in the corpus is built twice — once by
py2bin, once by `clang++` — run on this machine, and the outputs compared.
Reading the generated C tells you it is well formed and nothing about whether
it means the same thing, and this is the only thing that asks. C programs are
in there beside the C++ ones: the translator writes C, so a gap in the C front
end shows up as a C++ program that will not build, and a C program says which
of the two is at fault.

*Projects*: each project is a directory holding a program in several
files with headers of its own, built from its `main.cpp` the way `build.py` is
handed one — which is how a project reaches py2bin, and not how a single file
does.

*Targets*: every program built for all six machines. A construct can
translate perfectly and still fail to encode for one of them, and nothing else
asks.

Point it at your own program instead of the corpus:

```sh
tools/cpp_sweep.sh check src/main.cpp include
```

Everything is built through `build.py` — the entry point this readme gives
people, and the one `py2bin make` asks the same questions as. A sweep that
used some other route would be checking a path nobody takes, and it was:
`build.py` left the `.exe` off a Windows build, which `py2bin cc` has always
added, so a program built the documented way came out unrunnable and no test
noticed. `build.py` now takes the three answers on the command line
(`--target`, `--how`), which is what lets anything check it.

The corpus is where each of those answers ends up: a program goes in when
something about it was broken, so the thing that broke cannot come back
quietly. It is over two hundred programs now, and every one of them agrees
with `clang++`.

`tools/cpp_sweep.sh check src/main.cpp include` asks the same questions of
your own file — every target, and the comparison — and is the thing to run
before shipping.

It does not run the cross-builds; five of the six machines are not this
computer. 271 programs × 6 targets is 1626 builds, and the two projects are
built for this machine and run.

What is in the corpus is what broke at some point: enums, static members,
nested classes, range-`for`, member initialiser lists, default arguments,
named casts, `operator=`, deep inheritance, a container of base pointers, a
string made from a literal, every header above, and a program for each
container and each operator. `tools/cpp_differential.sh` still works
and is the meaning half under its old name. The test suite additionally
translates every corpus program on each change, so one that stops working is
caught whether or not the sweep is run that day.

The first run of the sweep found nine bugs, every one of which produced C that
compiled cleanly and meant something else: a member called `n` rewrote
`printf("outer\n")` into `printf("outer\this->n")`; a parameter named after a
member answered 200 where the answer is 105; a destructor in a nested block
was emitted at the end of the function. It has gone on finding them —
`return size * size;` read as a declaration of a pointer named `size`; a
`return` inside a block destroying only that block's objects; a rewrite that
looks around itself reading its own position against the wrong text, so a
class deriving from one in a header assigned to the base's *name*, and did so
only when a header was included. clang++ is the yardstick there and never a
dependency; py2bin still builds with no toolchain at all.

### Reaching it from npm

The compiler is a Python program, which is what lets it cross-build by
arithmetic rather than by toolchain. `npm/` in this repository is a thin
wrapper so a Node project can reach it without knowing that:

```sh
npx py2bin cc main.c util.c -I include -o app
```

It finds a Python 3.10 or newer, hands the arguments to it, and passes the
exit code back. If `python-to-binary` is not installed for that interpreter it
says so, and names the exact command for the one it found.

### Three questions, and nothing to type

```sh
py2bin make                 # installed with pip
python3 build.py            # from a clone, nothing installed
python3 get-py2bin.py       # no clone either - fetches one first
```

All three ask the same three things: which file is the program, which machine
it is for, and which of the two ways to build it - ship Python with it, or
compile it. Everything else is found or downloaded rather than typed - the
other `.py` files beside it, the libraries it imports, an interpreter for the
target, `web/` and `assets/` if they are there, and an `icon.ico` or
`icon.icns` if one is. What shape the result takes is not asked about: one
file, always, because that is the thing somebody can send.

The machine list offers **macOS, one binary for both** alongside the six, and
answering it produces a universal `.app` and `.dmg` in one pass. When a build
holds more than one architecture the last line reads them back out of the file
that was written:

```
  done: dist/app.dmg
  (the .app beside it is what the image holds)
  runs on: arm64, x86_64  (one file, both machines)
```

That last line is read from the bytes rather than restated from the question,
because "universal" is a claim about the file and a build that quietly
produced one slice should not look like one that produced two.

| target | ship Python with it | compile it |
|---|---|---|
| macOS | one executable, ~14 MB | a compressed `.dmg` holding the app, ~10 MB |
| Windows | one `.exe`, ~10 MB | one `.exe` that unpacks itself, ~11 MB |
| Linux | needs a Linux machine to build on | one executable, needing Python there |

Freezing needs a whole CPython built for the target machine. One is published
for Windows and is downloaded; for anything else it has to come from a machine
like the target. So a Linux target is frozen on Linux, and where that cannot
be done the question is not asked - compiling is stated and the build goes on.
Compiling carries an interpreter on macOS and Windows; nothing is published to
carry for Linux, so a compiled Linux program uses the Python already there.

`get-py2bin.py` is the one for a machine with no pip and no clone. It also
falls back to `curl`, `wget`, `fetch` or PowerShell when Python's own
networking fails - some runtimes keep the network from the interpreter while
the shell beside it can still reach out - and lends that fallback to the
library for the downloads the build itself makes.

Nothing above needs a path on this machine. With `--auto-fetch` the
interpreter is downloaded for the target being built, and `--fetch-package`
takes a name rather than a directory:

```sh
py2bin compile-capi app.py --target windows-x86_64 --crash-log \
  --auto-fetch --fetch-package psutil \
  -o dist/win/MyApp.exe
```

Every download is checked against a hash the index published before it is
used, and cached under `~/.cache/py2bin`, so a second build does not go out
again. A wheel is unpacked rather than carried as an archive - a `.whl` on the
path is a file nothing can import.

A macOS bundle carries a macOS interpreter, and until now that meant only a
Mac could build one. It does not any more: where the machine has no framework
of its own, a portable CPython is downloaded for the target, checked against
the checksum published beside it, and laid out inside the bundle. A Mac still
uses its own, which matches everything else about it.

A project that has no wheel for the target does not stop the build. Soon
after a Python release this is ordinary: a project publishes wheels for the
interpreters that existed when it was released, so the newest version may
have nothing yet - an older one is looked for first, and if none of them fit,
the package is named and the build goes on. The program is compiled either
way and only fails if it actually reaches for what is missing.

Those last two words matter. The embeddable CPython ships a `pythonXY._pth`
naming exactly two places - the zip it came with, and the directory beside it
- and once that file exists `sys.path` is those two entries and nothing else.
Packages copied into `Lib\site-packages` are invisible until the path file
names them, and what the program reports is `ModuleNotFoundError` for a
directory plainly sitting on disk. A windowed executable has no console to say
it in, so it looks like nothing happened at all. Placing packages and naming
them is therefore one step here, not two a caller has to remember to do in
order.

Two things worth knowing when assembling one by hand:

**A wheel has to match the interpreter's ABI, not just its version.** CPython
3.14 publishes `cp314` and `cp314t` wheels, the second built for the
free-threaded interpreter. The names differ by one character and only one of
them loads.

**Prefer the console build while diagnosing.** A GUI-subsystem executable
writes nothing where you can see it; the console one prints the same thing
immediately.

An icon is embedded with `py2bin.windows_icon.install_windows_identity`, which
also sets the name and version shown in the file's properties.

### Signing, and the disk image

A macOS target is signed and sealed as the last step of the build, once the
interpreter, the packages and the program's own files are all in place. Both
halves matter and both are checked by `codesign --verify --deep --strict`,
which exits 0 on what this produces:

| what | how |
|---|---|
| the executable | an ad-hoc SHA-256 signature, which is what the kernel checks in order to run it at all on Apple Silicon |
| the bundle | `CodeResources` hashing every file that ships, with no rules excusing anything from the seal |

The signature is ad-hoc: there is no Apple Developer ID and no notarisation,
because getting either means a paid account and Apple's own tooling. The
practical difference is Gatekeeper, and Gatekeeper only inspects apps carrying
a quarantine flag - which a file copied from a USB stick does not have, and a
file downloaded through a browser does. Downloaded, the app needs one trip
through **System Settings → Privacy & Security → Open Anyway**. Right-click →
Open no longer works; Apple removed it in macOS 15.

`--dmg` writes a mountable disk image beside the bundle:

```sh
py2bin compile-capi app.py --app --dmg -o dist/MyApp.app
```

There is no `hdiutil` behind that, because there cannot be - nothing under
`src/` may reach for a subprocess. The filesystem is written byte by byte, as
ISO 9660 with Joliet rather than the HFS+ `hdiutil` would emit. Two reasons
that fits: it is simple enough to write correctly, with no catalog B-tree, no
allocation bitmap and no extents; and macOS mounts files from it executable,
which is what an `.app` needs in order to launch. Being read-only costs
nothing for something whose purpose is to be dragged to `/Applications`.

Plain ISO 9660 allows eight characters, a dot and three more, which no real
bundle survives, so every name is carried twice - mangled into that shape for
the primary descriptor, and in full UCS-2 for Joliet, which is the tree macOS
reads. A symlink is refused rather than quietly flattened.

The image is compressed, in Apple's own UDZO form: the filesystem cut into
chunks, each deflated, with a table saying where each one went. A bundle is
mostly native code, which deflates to about two fifths - a 23 MB bundle
becomes a 9.5 MB image. What it holds is unchanged; macOS inflates as the
volume is read, so the app that comes out is the same size it always was.

### Measured on a real application

manim_app: 10,100 lines, pywebview + Pillow + pyobjc, built both ways on the
same machine, same CPython 3.14, against Nuitka 4.1.3. Both bundles carry an
interpreter and 73 native extension modules, which is what makes the sizes
comparable at all.

> **These three bundle tables were taken at 0.8.5 and have not been re-taken
> since.** Unlike every other table here they need the application's own
> virtualenv staged into wheels, which is a build this repository cannot run
> on its own. The machine is the same Apple M4 described under *Measured
> against Nuitka*; treat the sizes as accurate to a release or two ago rather
> than to today's `main`.

| | py2bin | Nuitka |
|---|---|---|
| whole `.app` | **66.0 MB** | 73.5 MB |
| main binary | **8.9 MB** | 28.9 MB |
| native extensions carried | 8.7 MB | 8.7 MB |
| start with the app's imports | 84.4 ms | **78.6 ms** |
| compile time | **20.1 s** | 88.3 s |

Verified from a copy moved elsewhere on disk: every module the program imports
resolves, a pty opens and echoes, Pillow still round-trips PNG/JPEG/GIF/BMP/
WEBP/TIFF, and the app starts with no traceback.

The same application has since been built for **three targets and run on real
machines** - Windows x86-64 as an `.exe`, macOS arm64, and Linux arm64 - and
works on all three. The numbers above are the macOS arm64 build, which is the
one this machine can measure; the other two are the author's report from the
hardware itself, which is evidence this repository's test rig cannot produce
for Windows at all. A fourth platform, iPad and iPhone, is
[on the App Store](https://apps.apple.com/app/id6764472686) and is **not** a
py2bin build - see the note under *Platforms*.

### One file, both ways

"One file" means different things on different platforms, and on macOS it
means something particular: an application *is* a directory, because Finder
runs `Contents/MacOS/<name>` and Gatekeeper reads `Contents/Info.plist` beside
it. Nuitka says as much in its own help - `--mode=app` is "onefile except on
macOS where it creates an app bundle" - and that is the right call, not a
shortcoming. What it leaves open is how much is *inside* the bundle.

`--onefile` on a macOS build folds the payload into the bundle's own
executable. The bundle stays a bundle; what changes is that it stops being
five hundred files.

| | files | to hand over | first start | later starts |
|---|---|---|---|---|
| py2bin `--app` | 495 | 66.0 MB | 84 ms | **84 ms** |
| py2bin `--app --onefile` | **3** | 23.0 MB | 4.3 s | 134 ms |
| py2bin `--app --dmg` | 1 image | **21.8 MB** | 84 ms | **84 ms** |
| Nuitka `--mode=app` | 255 | 73.5 MB | **79 ms** | **79 ms** |

Sizes and file counts are the application; the timings are a program that
performs the application's imports, because a window that opens cannot be
timed. The packed bundle unpacks itself once into a content-addressed cache
and runs from there, which costs a few seconds the first time and about fifty
milliseconds a run afterwards - the launcher is a shell stub that checks a
marker and `exec`s. Whether that is worth it depends on what is being shipped:
three files that are easy to sign, notarise and copy, against a start that is
as fast as it can be.

Nothing verifies the payload's digest at run time - it names the cache
directory, and it is taken at build time. What guards it is the launcher's own
signature: on arm64 the archive is carried inside `__TEXT`, which the ad-hoc
signature covers, so a payload edited after the build is killed by the kernel
before the stub runs. A flipped byte in the archive was checked and ends in
SIGKILL.

A true self-extracting single *executable* - not a bundle - is what py2bin
builds on Windows and Linux, and what Nuitka's `--mode=onefile` builds where it
can. On macOS Nuitka declines that shape once pyobjc is in the graph
(`package 'Foundation' requires '--mode=app'`), which is any pywebview
program; for a plain program it builds one, 4.5 MB against py2bin's 9.5 MB
`.dmg`, and pays 261 ms of unpacking on every run unless told to cache, or
771 ms once and 38 ms after if it is.

**What the one-file stub asks of the machine it runs on.** This is the one
place in py2bin where an artifact reaches outside itself, and it is worth
being exact about it. The stub is machine code and the payload travels inside
it, but the unpacking is handed to the platform: on macOS and Linux the stub
runs `/bin/sh -c` over a script that calls `mkdir`, `rm`, `rmdir`, `tar` and
`printf`, and on Windows it starts PowerShell. Run one with `PATH` emptied and
it stops at `mkdir: command not found`. Nothing is *read* from the machine at
build time - the audit above holds for every bundle kind - and the runtime the
bundle carries is its own copy, so this is a run-time dependency on five
ordinary commands and not on anything installed. It is still a dependency, and
the shape that removes it is a stub compiled from C by py2bin's own compiler:
the file primitives it needs (`open`, `read`, `write`, `mkdir`, `rmdir`,
`unlink`) are already in the C tier on all four POSIX targets, and Windows
reaches the same ground through the `<windows.h>` imports. A directory bundle
- anything without `--onefile` - has nothing to unpack and asks for none of
this.

### How the targets are reached

Every target binds its interpreter through the platform's own dynamic linker.
On macOS each architecture's encoder emits GOT and static reference sites and
one Mach-O writer lays out `__got`, the bind opcodes and `__DATA`; the two
architectures differ in four things and no more - the header's CPU, the page
segments align to, how `__text` states its alignment, and how a reference is
spelled. arm64 reaches an address in two instructions, a page and then an
offset into it; x86-64 uses one rip-relative displacement.

On Windows the import directory names several DLLs rather than one - the kernel
for process services, `msvcrt` for the C library half of the vetted ABI, and
`pythonXY.dll` for the interpreter. The Microsoft x64 call is not the System V
one with the registers renamed: System V allocates from two independent
counters, so the first pointer goes in `rdi` however many doubles precede it,
where Microsoft allocates by *position*. A float argument is copied into the
integer register as well, because a variadic callee reads it there, and the
caller reserves 32 bytes of shadow space regardless.

On all three, static storage lives in the image and is addressed PC-relatively,
never through a callee-saved register. A compiled closure handed to
`sorted(key=...)` is entered from inside CPython's own frames, and while those
frames are live that register holds CPython's value, not the program's. This
was found the hard way on arm64 (`x28`) and applies unchanged to `r15`.

Windows argument passing is the one that caught a real bug, and it is worth
naming because it is the kind that survives a structural check. Microsoft x64
does not take a prefix of System V's register order, it uses a different order:
the first argument is `rcx`, not `rdi`. The table here was System V's and the
Windows path took the first four entries of it, so every argument arrived two
registers out - which showed up as a `PyObject *` in `rdx` and an instruction
pointer somewhere in CPython's heap. It survived because nothing ran a Windows
image; the tests built one and read its structure, which is exactly what the
bug leaves intact.

An exe needs `pythonXY.dll` beside it or on the path. That is what you ship,
not something the compiler can settle.

## What `compile-capi` supports

Every row is checked by compiling it, running it, running the same source under
CPython, and requiring identical stdout and exit status.

| feature | |
|---|---|
| int, float, str, bytes, bool, None | ✅ |
| unbounded integers (`2 ** 200` exact) | ✅ |
| f-strings, format specs, `!r`/`!s`/`!a` | ✅ |
| list, tuple, dict, set, slicing, subscripts | ✅ |
| comprehensions and generator expressions | ✅ |
| `if` / `while` / `for` / `else`, `break`, `continue` | ✅ |
| chained comparison, ternary, `and` / `or` | ✅ |
| functions: defaults, `*args`, `**kwargs` | ✅ |
| lambdas and closures | ✅ |
| classes, `__init__`, methods, inheritance, `super()` | ✅ |
| dunder methods (`__repr__`, `__eq__`, …) | ✅ |
| decorators | ✅ |
| `try` / `except` / `finally`, `with` | ✅ |
| `import`, `from … import`, relative imports | ✅ |
| `global` / `nonlocal`, tuple unpacking | ✅ |
| the whole program: modules, packages and relative imports compiled in | ✅ |
| `__name__`, `__file__`, `inspect.signature` on compiled functions | ✅ |
| walrus (`:=`) | ✅ |
| `raise … from …` | ✅ |
| starred unpacking (`a, *b, c = …`) | ✅ |
| `match`: values, `\|`, captures, sequences, guards | ✅ |
| `match`: mapping and class patterns, `__match_args__` | ✅ |
| `class C(metaclass=M)`, and the metaclass a base carries | ✅ |
| `__annotations__` in a class body, so `dataclasses` works | ✅ |
| `enum`, `dataclasses` | ✅ |
| `[x async for x in it]`, and the set and dict forms | ✅ |
| `def m(self): yield`, and `async def` methods | ✅ |
| `async def` that yields (an async generator), `async for` over one | ✅ |
| `locals()` / `vars()` inside a function | ✅ |
| `globals()`, one-argument `eval` / `exec` | ✅ |
| `x += y` through `__iadd__`, in place | ✅ |
| `@property` with a `@v.setter` | ✅ |
| `...` as a stub body | ✅ |
| `gen.throw` / `gen.close`, `asend` / `aclose` | ✅ |
| `__new__`, `__init_subclass__`, `__class_getitem__` bound as Python binds them | ✅ |
| `lambda i=i:` inside a comprehension | ✅ |
| a closure capturing a comprehension's target (`lambda: i`), with Python's late binding | ✅ |
| a generator whose `for` unpacks (`for k, v in d.items(): yield ...`), and `(a + b for a, b in pairs)` | ✅ |
| `first, *rest = row` inside a generator | ✅ |
| a lambda's `__name__` (`<lambda>`) | ✅ |
| `typing.Generic[T]` as a base, and `__mro_entries__` generally | ✅ |
| a class inside a class body, at any depth | ✅ |
| `pickle` and `copy` of a compiled class or function | ✅ |
| `except*` (PEP 654), exception groups | ✅ |
| `if` / `for` / `try` in a class body | ✅ |
| complex numbers, `f = lambda self: ...` as a method | ✅ |
| `x @ y` and `x @= y`, and every augmented operator | ✅ |
| `xs[1:3] = ys`, `del xs[a:b]`, extended slices | ✅ |
| a module's own `__doc__` | ✅ |
| `from x import *` at module level | ✅ |
| `[await f(x) for x in xs]`, and the set and dict forms | ✅ |
| a string holding a lone surrogate | ✅ |
| `c and await g()`, `await g() if c else x`, `while await g():` | ✅ |
| a generator expression, evaluated when asked rather than at once | ✅ |
| a generator `def` inside an `if`, a `for`, or another generator | ✅ |
| `dir()` with no argument, in any scope | ✅ |
| `abc.abstractmethod`, `functools.wraps` - both write on a function | ✅ |
| `f.__annotations__`, `typing.get_type_hints`, `singledispatch` | ✅ |
| `f.__doc__` and a class's, so `help()` and `inspect.getdoc` answer | ✅ |
| `globals()` in any module of the program, answering with its own | ✅ |
| packages, `pkg/sub/deeper.py`, `from . import x`, PEP 420 directories | ✅ |
| `importlib.import_module("pkg.thing")` with the name written down | ✅ |
| a program that puts its own `src/` on `sys.path` | ✅ |
| CPython's compile-time `SyntaxWarning`s, at compile time | ✅ |
| `type(f).__name__` | ❌ |
| `sys._getframe()` | ⚠️ the module's frame only - a compiled function makes none |
| generators: `yield`, `send`, `yield from`, `return value` | ✅ |
| `async def` / `await`, driven by a real event loop | ✅ |
| `match`: starred sequence patterns (`[a, *rest]`) | ✅ |
| `yield` inside `try` / `except` | ✅ |
| `nonlocal`, as a cell a closure can rebind | ✅ |
| a closure over a name still moving, with Python's late binding | ✅ |
| unpacking into nested tuples, attributes, subscripts | ✅ |
| `yield`/`await` inside `try` / `finally` | ✅ |
| `yield`/`await` inside `with`, including suppression | ✅ |
| `async for` / `async with` | ✅ |

### Raising a class

`raise ValueError` names a class; `raise ValueError("x")` names an instance.
The two need different things from the C API, and asking `type()` for the
class of a *class* answers `type`, the metaclass - so the plainest raise a
Python program can write ended in

    SystemError: exception <class 'type'> is not a BaseException subclass

in every compiled program, of every kind, until it was found by an
`async for` whose protocol raises `StopAsyncIteration` without parentheses.
A class is now handed over on its own, which is the shape `PyErr_SetObject`
expects and normalises when the exception is caught.

### How `finally` and `with` are handled

The object a generator becomes is a class with `__iter__`, `__next__` and
`send`. The cleanup is *not* emitted as a real `finally:` around each block - a
`yield` returns from `__next__`, so a real one would fire on the way out of
every suspension. It is attached to the raising path as a synthesized handler
that runs the cleanup and re-raises, and the ordinary path reaches the same
cleanup by jumping to a block of its own.

`with` is expanded into the try it already stands for. The manager and its
`__exit__` are looked up once, on the type, before the body runs, so rebinding
the name inside cannot change which object is left; returning true from
`__exit__` suppresses, as it should. `async for` and `async with` take the
same route.

Because the cleanup is a block, and a block may suspend, it can hold a `yield`
of its own - with whatever was raised waiting in a name until it is done. A
`break` or `continue` leaving the region would jump past it, so a copy runs
immediately before the jump.

Two details are worth recording, because both produced answers that looked
nothing like their cause. `raise X` where X is a class had never worked in any
compiled program, and an `async for` raising `StopAsyncIteration` was the
first thing to notice. And a `return` here is signalled by raising
`StopIteration`, so the cleanup saw the frame leaving as a failure and passed
`__aexit__` a `StopIteration` where CPython passes `None`.

### The interpreter surface it may use

- A fixed table of 110 exported CPython entry points:
  `PyBytes_FromStringAndSize`, `PyCFunction_New`, `PyDict_New`,
  `PyDict_SetItem`, `PyErr_Clear`, `PyErr_ExceptionMatches`,
  `PyErr_GetHandledException`, `PyErr_GetRaisedException`, `PyErr_Occurred`,
  `PyErr_Print`, `PyErr_SetHandledException`, `PyErr_SetObject`,
  `PyErr_SetRaisedException`, `PyFile_WriteObject`, `PyFile_WriteString`,
  `PyFloat_AsDouble`, `PyFloat_FromDouble`, `PyImport_AddModule`,
  `PyImport_ImportModule`, `PyInstanceMethod_New`, `PyIter_Next`,
  `PyList_Append`, `PyList_New`, `PyList_SetItem`, `PyLong_AsLongLong`,
  `PyLong_FromLongLong`, `PyLong_FromString`, `PyLong_FromVoidPtr`,
  `PyMethod_New`, `PyNumber_Add`, `PyNumber_And`, `PyNumber_FloorDivide`,
  `PyNumber_InPlaceAdd`, `PyNumber_InPlaceAnd`,
  `PyNumber_InPlaceFloorDivide`, `PyNumber_InPlaceLshift`,
  `PyNumber_InPlaceMatrixMultiply`, `PyNumber_InPlaceMultiply`,
  `PyNumber_InPlaceOr`, `PyNumber_InPlacePower`,
  `PyNumber_InPlaceRemainder`, `PyNumber_InPlaceRshift`,
  `PyNumber_InPlaceSubtract`, `PyNumber_InPlaceTrueDivide`,
  `PyNumber_InPlaceXor`, `PyNumber_Invert`, `PyNumber_Lshift`,
  `PyNumber_MatrixMultiply`, `PyNumber_Multiply`, `PyNumber_Negative`,
  `PyNumber_Or`, `PyNumber_Positive`, `PyNumber_Power`,
  `PyNumber_Remainder`, `PyNumber_Rshift`, `PyNumber_Subtract`,
  `PyNumber_ToBase`, `PyNumber_TrueDivide`, `PyNumber_Xor`, `PyObject_Call`,
  `PyObject_CallNoArgs`, `PyObject_CallOneArg`, `PyObject_DelItem`,
  `PyObject_Format`, `PyObject_GC_Del`, `PyObject_GC_UnTrack`,
  `PyObject_GenericGetAttr`, `PyObject_GenericSetAttr`, `PyObject_GetAttr`, `PyObject_GetAttrString`,
  `PyObject_GetItem`, `PyObject_GetIter`, `PyObject_IsInstance`,
  `PyObject_IsTrue`, `PyObject_Repr`, `PyObject_RichCompare`,
  `PyObject_RichCompareBool`, `PyObject_SetAttr`, `PyObject_SetAttrString`,
  `PyObject_SetItem`, `PyObject_Size`, `PyObject_Str`,
  `PyObject_Vectorcall`, `PyObject_VectorcallMethod`, `PyRun_SimpleString`,
  `PySequence_Check`, `PySequence_Contains`, `PySequence_GetItem`,
  `PySlice_New`, `PySys_GetObject`, `PySys_WriteStdout`, `PyTuple_GetItem`,
  `PyTuple_New`, `PyTuple_Pack`, `PyTuple_SetItem`, `PyType_FromSpec`,
  `PyType_GenericAlloc`, `PyUnicode_CompareWithASCIIString`,
  `PyUnicode_Concat`, `PyUnicode_DecodeUTF8`, `PyUnicode_FromString`,
  `PyUnicode_InternFromString`, `PyUnicode_Join`, `Py_DecRef`,
  `Py_EnterRecursiveCall`, `Py_Finalize`, `Py_IncRef`, `Py_Initialize`,
  `Py_IsInitialized`, `Py_LeaveRecursiveCall`
- Every one is a real exported function - not a macro, not a `static inline` -
  with a fixed count of word-sized arguments, and a test asserts each is
  exported by the running interpreter's dylib. That is why this compiler never
  reads `Python.h`: the preprocessor could include it, but what is inside is
  macros, inline functions and struct layouts it does not implement, so the
  table is written out instead.

### How fast each one is

**Apple M4** (10 cores, 24 GB, macOS 27.0, arm64) against **CPython 3.14.3,
python.org framework build** - the interpreter these binaries actually bind.
This machine also carries a Homebrew 3.14.3; the two do not perform alike, and
timing against the wrong one is the easiest way to publish a number that is
not true. The harness asks a compiled program which interpreter it ended up
using and times that one.

300,000 iterations a row, nine fresh processes each, median taken, timing only
the hot loop so neither column pays for start-up. Higher is better.

| | py2bin | CPython | |
|---|---|---|---|
| direct function call | **2.8 ms** | 6.9 ms | **2.43×** |
| a call naming an argument | **3.3 ms** | 7.7 ms | **2.30×** |
| integer arithmetic | **5.0 ms** | 8.2 ms | **1.65×** |
| `while` loop | **4.4 ms** | 6.4 ms | **1.45×** |
| comparisons | **3.6 ms** | 4.6 ms | **1.26×** |
| float arithmetic | **5.2 ms** | 5.6 ms | **1.07×** |
| `try` that does not raise | **3.4 ms** | 3.6 ms | **1.05×** |
| `in` on a list | **8.8 ms** | 8.9 ms | **1.02×** |
| list append | 5.1 ms | 5.0 ms | 0.97× |
| comprehension | 5.5 ms | 5.4 ms | 0.97× |
| dict store | 8.1 ms | 7.7 ms | 0.96× |
| `and` / `or` | 5.9 ms | 5.6 ms | 0.95× |
| exception raise/catch | 21.9 ms | 19.2 ms | 0.88× |
| f-string | 21.8 ms | 17.3 ms | 0.80× |
| `isinstance` | 7.4 ms | 5.9 ms | 0.80× |
| string concatenation | 15.6 ms | 12.3 ms | 0.78× |
| subscript | 8.3 ms | 5.9 ms | 0.71× |
| module global read | 5.3 ms | 3.6 ms | 0.68× |
| dict lookup by string | 6.8 ms | 4.5 ms | 0.66× |
| attribute read | 6.2 ms | 3.7 ms | 0.60× |
| chained compare | 11.7 ms | 6.7 ms | 0.57× |
| `for` over a list | 5.2 ms | 2.8 ms | 0.54× |
| closure call | 12.5 ms | 6.4 ms | 0.51× |
| attribute write | 6.2 ms | 3.0 ms | 0.49× |
| instantiation | 36.6 ms | 15.9 ms | 0.43× |
| tuple unpack | 15.0 ms | 5.5 ms | 0.37× |
| method call | 18.2 ms | 6.5 ms | 0.36× |

**Eight of twenty-seven beat the interpreter; fourteen sit at 0.80× or
better.** The wins are where a call, a lookup or an allocation stops happening
at all - a named argument placed at compile time, arithmetic in registers, a
direct C call. The losses track how many C-API calls an operation costs, where
the interpreter's specialised bytecode does the same work inline.

Two of those numbers are the price of being right rather than fast, and both
were measured before being accepted. `for` over a list went from 0.66× to
0.54× when `x += y` started meaning what Python means - branching to skip the
in-place operator was tried and measured *worse*. And a faster method call
exists: `PyDescr_NewMethod` was implemented, worked, and was reverted, because
a method reached that way is a `builtin_function_or_method` - `inspect.ismethod`
answers False and `self` appears in the signature, which is what once stopped
pywebview binding a compiled method.

How each row got where it is - the fixes, the five optimisations that measured
flat or slower, and the before-and-after of each - is in
[the guide](docs/DETAILED_GUIDE.md).

### Every route on one grid

Milliseconds for a whole run, start-up included, best of nine, on an Apple
M4. Each row is one program written three times - Python, C, C++ - and every
column printed the same answer.

| workload | CPython | `freeze` | `compile-capi` | py2bin C | py2bin C++ | `clang -O0` | `clang++ -O0` | `clang -O2` |
|---|---|---|---|---|---|---|---|---|
| print one line | 16.6 | 22.6 | 12.8 | 2.2 | 1.8 | 2.0 | 1.9 | 1.9 |
| integer loop | 879.5 | 891.6 | 109.8 | 78.7 | 78.3 | 78.0 | 77.1 | 62.2 |
| function calls | 152.7 | 159.1 | 33.3 | 10.7 | 10.6 | 11.1 | 11.0 | 6.6 |
| float loop | 451.6 | 467.2 | 37.4 | 15.8 | 16.3 | 20.1 | 25.0 | 9.3 |
| sieve over an array | 474.8 | 478.1 | 394.5 | 16.4 | 26.4 | 20.8 | 51.0 | 12.7 |
| a million `to_string` appends | 78.3 | 88.3 | 54.7 | 7.5 | 40.3 | 31.0 | 23.7 | 30.1 |
| a map filled and read | 153.8 | 162.4 | 107.3 | - | 127.7 | - | 108.8 | - |

`freeze` carries the interpreter and runs at its speed, a few milliseconds
of unpacking behind it. `compile-capi` is ahead wherever the work is numbers
and close to the interpreter where it is objects. C and C++ are level with
`clang -O0` on loops and calls. The C++ string row is slower than
`clang++` because every `std::string` here is on the heap, short or not, and
the map row because `std::unordered_map` is an ordered tree.

## What it guarantees, and what it does not

A compiler that is *nearly* right about semantics is worse than a slow one,
because the difference shows up as a wrong answer rather than an error. This
is what `compile-capi` promises, and where it knowingly stops.

Inside an `except` block the exception being handled **is** on record:
`sys.exc_info()` answers with it, including through a call made from the
handler, and an exception raised there takes its `__context__` from it, so a
traceback keeps its "during handling of the above exception" chain. It is put
back on the way out whichever way the clause leaves - falling off the end,
returning, breaking, or raising - and put back to what was there rather than
cleared, so handlers nest.

**A call that names an argument is no longer slow.** It was the worst row
here for a long time - `helper(t, step=1)` measured 0.13x the interpreter,
then 0.18x, then 0.27x as the caller stopped allocating a tuple and a dict
per call and the callee stopped rebuilding a dict from `kwnames`. All of that
was work to make the run-time binding cheaper, and the binding did not need
to happen at run time at all: which parameter a name is for is settled by the
call site and the `def`, and where both are in the same module both are in
front of the compiler. Placed there, `f(a, step=1)` is written as `f(a, 1)`
and is an ordinary call - which means it inlines, and the loop around it
holds its values in machine registers. The row is **2.26x faster than the
interpreter**, from 27.8 ms to 3.4 ms.

What is left goes through the callable, as it always did: a `**mapping`, a
name that is not a parameter, a parameter given twice, a gap with no way to
say "default here", a reordering that would move a side effect, or a callee
that is not a plain function in this module.


### It behaves as CPython does

**Names the program binds are the program's.** `def len(x)` of your own, a
local called `str`, a `super` bound to something else, a module-level `add`
shadowed inside a function - the compiler reaches past a name to a C entry
point only when nothing in the program has bound it. Getting this wrong is
silent, which is why each one is pinned by a test.

**Integers do not stop at 64 bits.** A local the analysis holds in a register
carries an overflow check, and the arm that overflows hands the operation to
`PyNumber_Add` and its unbounded arithmetic. `2 ** 200` is exact.

**Floats are floats.** A value that entered as `1` comes out as `1`, not
`1.0`; `-0.0` stays distinct from `0.0`, which the constant pool learned the
hard way. Division by zero raises where C would answer an infinity.

**Evaluation order is Python's.** Arguments are evaluated left to right before
the call; `print(7, 1 // 0)` writes nothing before it raises; a function
written out at its call site is only written out when the substitution
provably preserves the order and the number of evaluations.

**`__len__`, `__getitem__` and the rest run exactly once.** Every fast path
that has a slow arm hoists what it measured *out* of the arms, because the
slow arm re-evaluates its tree, and a `__len__` that printed would have
printed twice.

**Exceptions are the interpreter's.** The class, the message, the
`__cause__`, the traceback and what `except` matches all come from CPython;
nothing here re-implements them.

**`sys.argv` holds what the process was started with**, recovered from the
operating system - the embedded interpreter is handed no argument vector.

### It knowingly differs

**A generator expression is built eagerly.** `(x for x in source)` gathers
into a list and hands back an iterator over it. An infinite source will not
terminate and the memory is spent up front. Every generator in the programs
this targets is consumed immediately, which is the case the trade is made for.

**`builtins.len` and `builtins.str` replaced at run time are not observed.**
Those two go straight to `PyObject_Size` and `PyObject_Str` when the program
has not bound the name. Checking `builtins` on every call was written and
measured: a dictionary probe in the innermost loops a program has, costing a
fifth of the running time of a loop that calls both. `print` *is* checked,
because harnesses replace it to capture output and the check is nothing
against the write.

**Attribute access is slower than the interpreter's.** CPython caches
`LOAD_ATTR` against the type's version tag and reads the value straight out of
the instance. Doing the same means reading `ob_type` out of an object this
compiler treats as opaque - which is what lets one binary run against a
CPython it was not built against. The trade is deliberate; the cost is in the
table above.

**What is still refused is refused by name**, with a `file:line:col`, rather than
approximated. What is left is `type(f).__name__` and `sys._getframe()`, and
those are structural rather than unfinished: a compiled function is a
`builtin_function_or_method`, which is not spelled `function` and makes no
frame. Each says what to do instead where there is something to do.

Three things used to be on that list because they write on the function they
are given: `abc.abstractmethod` sets one attribute, `functools.wraps` sets
six, and a `def` with annotated parameters writes `__annotations__`. Between
them they are how a great many programs begin, how nearly every decorator is
written, and how most modern Python is typed. A function the source decorates
with either of the first two - or annotates, in a program that reads
annotations anywhere - is now handed over inside a small object that can hold
what they write and binds like a method afterwards.

Only in those cases: every other function stays the plain compiled one, and
the extra hop this costs to call is paid by nobody else. Annotations are
recognised separately from the two decorators because annotating a parameter
is far commoner than asking what the annotation was, and a program that never
asks compiles to exactly what it compiled to before.

## When it does not work

The failures worth recognising, and what each one actually means.

**`ModuleNotFoundError` for something you bundled.** The program is not
finding what was carried beside it. Check that the directory `--site` named is
where the packages actually landed; a bundle moved without it will not find
them. This was also a bug of ours through 0.8.4 on Linux, where the program
asked CPython where it was and CPython answered with its own installation -
fixed in 0.8.5.

**A wheel has no build for your target.** `--auto-fetch` says so by name and
carries on without it. PyPI has no macOS wheel for a Windows-only package and
none of pyobjc for Linux. Supply one with `--wheel-dir`, or leave the package
out with `--exclude`, which now also stops it being fetched.

**The Linux binary starts and no window opens.** pywebview and anything like
it needs a GUI toolkit, and a distribution's own bindings are built for the
distribution's Python rather than for the one you are linking. Bundle a Qt
backend with `--fetch-package PySide6-Essentials --fetch-package
PySide6-Addons`, and expect the machine to have Qt's ordinary runtime
libraries - on Debian and Ubuntu `apt install libqt6webenginecore6` pulls the
whole set.

**`libpython3.x.so` not found.** A `compile-capi` binary links the interpreter
rather than carrying one, which is what keeps it small. The machine needs that
CPython. Use `--embed-python` with `--app` on macOS to carry it instead.

**The macOS app will not open on another Mac.** Every Mach-O inside a bundle
has to be signed *after* everything is in place, which `--app` does. If you
change a file inside a built bundle, seal it again.

**`python -m build` started asking which machine to compile for.** This
repository's `build.py` shares a name with the PEP 517 packaging frontend, and
`-m` puts the working directory first on the path - so from a clone the
command found this file, took `--outdir` for the name of a program, and wrote
an app bundle where a wheel was wanted. It now notices (`__spec__` is set for
`-m` and `None` for a script) and hands over to the real frontend, or says how
to install one. `python3 build.py` is unchanged.

**`--icon` did nothing on Linux.** An ELF has nowhere to carry one; Linux
reads an application's icon from a `.desktop` entry. py2bin says so now rather
than accepting the flag in silence.

## Measured against Nuitka

### Against Nuitka, on getting Python right

Speed is measured further down; this is the other question. Seventy-eight
whole programs, each compiled by both and its output compared against what
CPython answers for the same source - stdout and exit code, character for
character. **Nuitka 4.1.3**, macOS arm64, CPython 3.14.3, the same source and
the same machine for all three columns. Nuitka warns that 3.14 is only
experimentally supported by that release, which is worth knowing before
reading the two it gets wrong.

| | py2bin | Nuitka |
|---|---|---|
| answers exactly what CPython answers | **69** | **76** |
| answers something else | 6 | 2 |
| refuses, with a `file:line:col` | 3 | 0 |

Nuitka is ahead, and it should be: it is a mature project that reimplements
CPython's semantics rather than restricting them. Where the two differ:

| program | py2bin | Nuitka | what it is |
|---|---|---|---|
| `type(f).__name__` | ✗ | ✗ | **neither** says `function`: py2bin says `builtin_function_or_method`, Nuitka says `compiled_function` ([its own `tp_name`](https://github.com/Nuitka/Nuitka/blob/develop/nuitka/build/static_src/CompiledFunctionType.c)) |
| `f.__code__.co_code` | ✗ | ✗ | **neither** has bytecode to give. Nuitka [says so](https://nuitka.net/user-documentation/user-manual.html); py2bin has no code object at all |
| a debugger attached to a compiled function | ✗ | ✗ | **neither**: there is no tracing to attach to |
| `sys._getframe()`, `sys.settrace` | module frame only | ✓ | Nuitka builds real frames; a py2bin function makes none, which is part of why its calls are faster. Each module body runs under one real `<module>` frame, which is what pydantic and `namedtuple` look for |
| a traceback naming a source line | ✗ | ✓ | Nuitka carries code objects with filenames; py2bin prints the exception line alone |
| `inspect.getsource` | ✗ | ✓ | there is no source beside the binary to read |
| `locals()` inside a generator | refused | ✓ | its names live on the object that runs it, so an answer would be the wrong one |
| `except*` (PEP 654) | ✓ | ✗ | py2bin rewrites it and agrees with CPython on 42,100 shapes; Nuitka answers differently |

What is left is one fact and its consequences: a compiled function is a
`builtin_function_or_method`, so it is not spelled `function`, has no code
object, and makes no frame. That is what makes a direct call 2.4x faster than
the interpreter - the frame is most of what a call costs, and Nuitka builds
one. Two of these rows are not a py2bin problem at all: **neither** compiler
says `function`, and neither has bytecode to hand back.

Everything that *needs* a function to hold something now gets one that can:
`abc.abstractmethod`, `functools.wraps` and an annotated `def` are each handed
a small object that holds what they write and binds like a method. Nothing
else pays for it - a module-level function is called directly in C and never
goes through the name at all.

**A corpus somebody wrote covers what somebody thought of.**
A fuzzer covers what nobody thought of: programs drawn
at random from the grammar, compiled, run, and compared with the interpreter
character for character. Seeds are program numbers, so anything it finds is
reproducible.

Of 1,500 generated programs, **1,494 match exactly and none is refused**. The
six that differ all printed a function object - the `PyCFunction` fact again,
and the only difference this has ever turned up.

The corpus is run against CPython before every release, on the machine
described above. It, the test suite and the benchmark cases are kept with the
development tree and are not part of this repository, and nothing runs them
on a push: every number quoted here comes from running them locally rather
than from a green tick.


**Apple M4** (10 cores - 4 performance, 6 efficiency - 24 GB, macOS 27.0,
arm64), same CPython 3.14.3 python.org framework build for all three columns,
same source. **Nuitka 4.1.3** with `--standalone`, driving Apple's clang; this
driving its own C compiler.

Whole-process time - start-up included, because that is what someone running
the artifact waits for - median of 5 runs, seconds.

| | this | CPython | Nuitka |
|---|---|---|---|
| function calls | **0.020** | 0.037 | 0.035 |
| a call naming an argument | **0.020** | 0.044 | 0.043 |
| integer arithmetic | **0.062** | 0.101 | 0.095 |
| `while` loop | **0.056** | 0.084 | 0.061 |
| nested loops | **0.022** | 0.026 | 0.028 |
| string building | **0.022** | 0.026 | 0.026 |

The keyword row is new here, and it is the one worth reading twice. Before the
placement pass it measured **0.109 s** - two and a half times slower than
Nuitka and slower than not compiling at all. The same case is now 0.020 s,
which is 2.15x faster than Nuitka rather than 2.5x slower. That is one change
in the compiler, not a faster machine: both numbers were taken on this one,
minutes apart, against the same Nuitka build.

Read these as whole-process numbers and not as pure throughput. Two of the
five rows finish in under thirty milliseconds, and start-up is a large share
of those - which is a real difference between the three rather than a
distortion, and the table below measures it directly. The wider margins are
the loops and the calls, where the register work and the inlining show up.

The rows are what `run.py` measures at a finer grain, and the two agree:
calls, integer arithmetic and loops are where this compiler is ahead. Its
weaknesses do not appear here at all, because a whole-program benchmark of
five loops does not touch method dispatch or instantiation - for those, read
the twenty-seven-row grid above, where they sit at 0.36×. **Put a hot loop at
module level rather than in a function and this advantage disappears**: names
at module scope are not narrowed into registers, which cost 1.41× → 0.73× on
the `while` loop when measured directly. Every case here therefore puts its
loop in a function, as any real program does.

Both compile the same source on the same machine against the same CPython
3.14. Nuitka drives Apple's clang; this drives its own C compiler, which is
the whole point of the row below it.

### What a build costs

Run time is what a user waits for; build memory decides whether the build runs
at all. py2bin writes the machine code, the object file and the container in
Python and never starts a C toolchain. Nuitka writes C and hands it to Apple's
clang. Peak resident set of the **whole process tree**, sampled every 25 ms.

Nuitka keeps a ccache; py2bin has no build cache of any kind, so its column is
the same in both. **Cold** is a first build or a CI runner
(`--disable-cache=all`); **warm** is Nuitka's second build.

| what is being built | py2bin | | Nuitka cold | | Nuitka warm | |
|---|---|---|---|---|---|---|
| a small program (~10 lines) | **42 MB** | **0.1 s** | 557-656 MB | 16.5 s | 296 MB | 3.7 s |
| 200 functions | **186 MB** | **2.0 s** | 681 MB | 18.1 s | 423 MB | 4.9 s |
| 1,000 functions | **602 MB** | **7.3 s** | 946 MB | 22.0 s | 713 MB | 8.1 s |
| 3,000 functions | 1,567 MB | 21.3 s | 1,744 MB | 35.5 s | **1,516 MB** | **17.5 s** |

On a small program a build costs a seventh of a warm Nuitka's and runs in a
tenth of a second. **The advantage narrows as the program grows** and is gone
by three thousand functions: nothing here streams - the whole module is held
as objects, then as C, then as machine code, all at once - so memory grows
with the program while Nuitka's is dominated by a fixed toolchain cost.

**The C toolchain is counted**, and it is most of Nuitka's column: building a
small program, its tree holds `clang` at 181 MB and `ld` at 150 MB beside
Python's 300; at three thousand functions `ld` alone holds 1,210 MB. py2bin's
tree holds one Python process and nothing else.

And what the artifact costs to start:

| | startup | on disk |
|---|---|---|
| this, `compile-capi` | **10.1 ms** | **49 KB** |
| CPython | 13.8 ms | - |
| Nuitka `--standalone` | 15.4 ms | 17.2 MB |

## Compiling asks for an interpreter and nothing else

There is no `import ctypes` anywhere on the path from Python source to machine
code, which a test asserts by compiling a program in a fresh interpreter and
listing what got loaded. `ctypes` is stdlib and so would pass an
imports-only-the-standard-library check, but it pulls in `ctypes.util` and
through it `subprocess` - and there are Pythons, the one on a phone among them,
where a subprocess is not something a program may have.

`py2bin.cabi` does use `ctypes`, because calling a C-API entry point from
Python is what it is for. What the compiler needs from it is only the table
saying which library each symbol lives in, and that table lives in
`py2bin.cabi_tables`, which imports nothing at all.

## What “pure Python” means

The **py2bin implementation** imports only Python standard-library modules.
Both `[build-system].requires` and runtime dependencies are empty. The test
suite checks these invariants.

This guarantee applies to py2bin itself. A user who asks py2bin to package
Torch, `bpy`, Manim, NumPy, or another third-party project is explicitly asking
to carry that project's code and native files as application payload. Those
projects may have been implemented using C, C++, Rust, Cython, CUDA, or other
tools; py2bin neither claims ownership of that code nor recompiles it.

`py2bin compile` does not import or invoke Cython, Nuitka, mypyc, Rust, a C/C++
compiler, PyInstaller, Docker, or a native bootloader. Supplying binary wheels
to `freeze` also avoids local native builds, but it does not turn those wheels
into py2bin-authored machine code.

Native binaries are always target-specific—there is no single machine-code file
that runs on every OS and CPU. `py2bin` can manufacture PE/ELF/Mach-O files in
pure Python as target backends are implemented. Third-party native packages
remain tied to their operating system, CPU architecture, Python ABI, drivers,
and system libraries, so full-library bundle mode uses a compatible Python
runtime while native mode progressively replaces Python semantics with its own
runtime and library adapters.

## Release notes

The full history, with the reasoning behind each fix, is in
[the guide](docs/DETAILED_GUIDE.md). This is the short form.

### 0.9.13 - what is copied, what is moved, and what a call builds

**C++: a class with both a copy and a move may be held in any container.**
It was refused by name. `std::move(x)` is now carried down to the place a
copy would be made, and that place asks whether what it copies from may be
taken from: a parameter taken by value, an element a container builds, a
member, a base, what a function returns or throws. `push_back`, `insert`,
`erase`, `resize`, `std::sort`, `std::swap`, `std::map`, `std::optional` and
the rest make the copies and the moves clang++ and its library make, in the
same order, on the programs compared. A temporary handed over by value is
the parameter, with no copy between, and a local that is returned is built
where the caller wants it. A `const` local is copied, and a class that can
only be moved works in the same places.

**C++: these gave a wrong answer, with nothing said.**

*An object built from an argument was never destroyed.* `f("text")` where `f`
takes a `const std::string &` makes a string, and its storage was never given
back; a class that counts its objects counted one too many. It ends with the
statement now. In a loop's condition it is built again on every pass, where
it was built once.

*What a condition builds outlived the condition.* `if (locked(Guard(m)))`
held the lock through both branches and to the end of the block. It is let
go before the branch runs, as it is in `switch` and on either side of `&&`
and `||`.

*`nullptr` handed to a function taking a smart pointer or a `std::function`
by reference* - `v.push_back(nullptr)`, `look(nullptr)`, a default of
`nullptr` - passed no object at all, and the program crashed when it was
read.

*`T t = v.back();`*, and a copy of anything else a call answers by reference,
was not destroyed at the end of its scope.

*A call answering a reference could run too early.* In
`p != nullptr && p->name() == "x"`, where `name` answers a `const std::string
&`, the call was made before `p` was asked about; `p ? p->name() : other` and
the parts of `cout << a() << b()` had the same fault. Each now runs in its
turn, and only if its turn comes.

*Two members declared together, each with a value* - `std::string a = "x", b
= "y";` in a class - gave the second one nothing.

**C++: classes that derive from more than one, and from templates.** A class
template may derive from another (`template <typename T> struct V : P<T>`),
and a constructor may build a base by its template's name (`: P<int>(a, b)`)
and every base after the first (`: Logged(name), Shape(4)`): each was
refused. So was calling a method on a container that a base holds, from
outside the class - `d.items.size()`.

**C++: what is reached through a smart pointer.** A tree of `unique_ptr`
nodes can be written the ways it usually is: `if (key < node->key)` where
`node` is a `const std::unique_ptr<Node> &`; `node->left->key`;
`node->name + "!"`; and the walk that keeps a `std::unique_ptr<Node> *` and
asks `while (*link)`. A function that answers a reference may answer `*it->second`
or `*held.pointer`. `cout << shape->name()` works in a loop over a vector of
holders where `name` is pure virtual. A factory whose methods answer
`std::unique_ptr<Base>` may return `make_unique<Derived>(...)`, and that may be
assigned to a member, an element or a `shared_ptr`.

**C++: these were refused as well.** `make_unique<Node>(1, nullptr)` and
`emplace_back(nullptr)`. `v[1] = 5` and `m[k] = 5` where the element is an
`std::optional` or any class with an assignment of its own. `v[1] ? a : b`,
`!v.back()` and `*v[1] == 4` on elements that are smart pointers. A
`std::list` and a `std::deque` made from a range, from a count, or from a
count and a value. A struct holding members with no default constructor,
built from a list of values. `static_cast<T &&>(x)`. A subscript on a member
of an element (`t.kids[0].w[1]`), a literal assigned through a `std::string
&`, and default arguments whose type has parentheses in it
(`std::function<int()> f = nullptr`). A constructor taking a
`std::initializer_list` on a class template, and one taking a list of lists,
which is how a matrix is written. `items(count, value)` in a constructor's
list, where the value is a parameter. `auto a = f(), b = g();`, and `for
(auto it = v.begin(), end = v.end(); ...)`. `and`, `or` and `not`. Member
templates that call each other, or are given some of their arguments. A
`std::function` over a class template's own type. `std::next`, `std::prev` and
`std::distance`. `throw std::runtime_error("no " + name)` where `name` is a
reference. `*a + *b` on pointers to objects. A function that returns a
global, or a reference it holds. A variable named as a library function is
(`Money end(10);`).

**Several names in one declaration.** Braces may stand on any of them:
`vector<string> v{"x", "y"}, w(2);`, `int a{1}, b = 2;`, `Held two[2] = {...},
rest[3];` and `for (int i{0}, n = 3; ...)` were compile errors. So were a
pointer or a reference given its value in braces beside other names, as in
`double h{1}, *p{&h};`. `std::move(first, last, out)` moves a range, and
`copy_backward` and `move_backward` are there with it.

**C++: what exceptions leave behind.** A list cut short by an exception
destroys the members it had built and no others, and so does an array, a `new`
and a list that is thrown. A copy that throws - of an argument, a pair, an
optional, a member - leaves nothing half made. What `throw Error{...}` throws,
and a local a function returns, are built where they are going to be, in a
program that throws as in one that does not. A handler takes a type by any name
it has: with `typedef long long big;`, `throw 7LL` went past `catch (big n)`.
`throw true` is a `bool`, and `throw big(7)` builds. `std::variant` holds the
alternative it has and nothing of the others; it takes two or three.

**C++: closures and functions held as values.** A `std::function` keeps a
closure that holds objects in storage of its own: the closure's class needs no
default constructor, it is destroyed when the function is given something else
or `nullptr`. An object with a call operator may be put in one whatever its
constructors take (`std::function<int(int)> f = Mul(4);`), in a list of them
too. A lambda may stand inside a list (`Button b{"ok", [&](int n) { ... }};`),
in a function template, and in a condition, and sees the members it uses. A
call through a function pointer that answers an object makes no copy.

**C++: everyday lines that did not build, or were read wrongly.**
`return f(x);` in a method, and `new T(f(x))`, build one object. `T *p = new
T(std::move(other))` works on a class with no constructor of its own.
`std::string s{'a', 'b'}` is the text and not a count. `'a' + 'b'` is a
number. `"-" + *p` and `"-" + p[1]` where `p` points at strings. `*it++`,
`V b = ++a;`, `x.operator+(y)` and `++*p`. A name is the one the nearest scope
declares, whatever else in the file is called the same. A template's members
are written out where they are used, so one that would not compile for a type
is no error until it is. Operators and default arguments may be given to
methods defined outside the class. `static` objects in functions are built
once, and the object a method is called on is worked out before the arguments
are. `while (std::cin >> x)`, `std::atomic`'s `++`, `--`, `+=` and `-=`,
`auto p{3}, q{4};`, `T &&r = f();` and a member function called on what
another answers. `1 + n` where only `operator+(const Num &, const Num &)` is
written, `using Base::step;` beside a `step` of the class's own, a class of
the same name inside two functions, `for (const P<int> &p : v)`, and
`std::unique_ptr<A> held(new A());` outside every function.

**C: numbers.** `strtod`, `atof`, `scanf`, `std::stod` and `cin` give the
nearest `double` to what is written, whatever its length, and `sin`, `cos`
and `tan` are right for arguments of any size. `%08f` of an infinity is
padded with spaces, and `%#08o` with zeros. `int i = (int)2.9;` outside a
function, or in a `static`, builds.

**Windows programs.** A program built for Windows could be given bad memory by
its first allocation, or end without a word; both are put right. Atomics,
`printf` inside functions, calls with more than eight arguments, imported
functions used as values, variable-length arrays and large stack frames work.
`size_t`, `std::string::npos`, `std::streamsize` and the distance between two
pointers are eight bytes, `uniform_int_distribution` keeps to a range wider
than four, `time_t` is what the library expects, `rename` replaces, an
`ofstream` ends the lines of a text file with `\r\n`, and the few functions
Windows has no equal of are refused by name. On Linux a program that ends with
threads running ends all of them. Building for Windows and for another system
in one Python process no longer mixes up their types.

**Speed.** Translating C++ takes less than half the time it did for a short
program (5.2 seconds of processor time against 11.4) and three fifths of it for
one of nine hundred lines (31.4 against 52.1). A text the translator had already
read was being read again each time it was asked about, and only what a
program can reach is written out.

A parameter taken by value is destroyed when the function returns. C++ leaves
that to the compiler, and clang++ waits for the end of the whole expression,
so a program that prints from its destructors can show the two in a different
order.

Still not accepted: `c ? &kid : &base` on two classes, an anonymous union
with a member that has a constructor, `std::get<T>` on an element of a
container, `alignas`, a static member that is itself a template, a generic
lambda taking a pack, a `unique_ptr` whose deleter is a pointer to a function,
a member given a list where it is declared (`V v{1, 2};`) when its class takes
a `std::initializer_list` beside another constructor, a `std::variant` of
four or more, `std::mt19937_64`, and a `count_if` over a `std::list` given a
lambda. A `std::atomic` takes eight bytes whatever it holds, so `sizeof`
of one, or of a class with one in it, is not what clang++ answers.

2840 tests; 1847 C and C++ programs against clang on the host, and 9 more with
no reference; 15 projects; 11162 builds across six targets, and the same
programs run on Linux x86-64, Windows x86-64 and Windows arm64; 152 Python
programs against CPython through `compile-capi`.

### 0.9.13 - objects in arrays, and what a declaration leaves unsaid

**C++: these gave a wrong answer, with nothing said.**

*An array of objects was built and never taken apart.* `C a[2];` in a
function ran two constructors and no destructor, so an array of strings
leaked and a count of live objects was wrong. Every way out of the scope now
takes the elements apart, last first: the end of the block, `return`,
`break`, `continue`, `goto` and an exception - including one thrown by the
constructor of a later element, which leaves the earlier ones to be
destroyed. A `static` array in a function is built once and not at every
call.

*An array of objects outside a function*, given its values as objects - `C
g[2] = {C(1), C(2)};` - was filled with the bytes of temporaries that had
already been destroyed, and elements the list did not reach were never
built. Each element is built where it stands before `main`, in any number of
dimensions, and taken apart after it.

*`delete p` on a class with a virtual destructor of its own making* did not
destroy the class's own members, and *a constructor that delegates to
another* built the members twice.

*A class with both a copy and a move in a `std::vector`* is refused by name,
because what the container runs cannot yet be told apart. The refusal looked
for `vector<T>` and missed it written as `std::vector<T>`, which was built
all the same. It is now asked of every container that makes values of the
class, however it is written; `std::unique_ptr` and `std::shared_ptr`, which
only point at one, are not refused.

**C++: these were refused.** `std::swap` on a class with both a copy and a
move, and the copy and the move C++ writes for a class that only holds one.
An object declared on the end of its class - `struct P { ... } a(1), *b;`.
File-scope objects built with braces, several to a line, or from a call.
Members a class inherits, reached through an element or any other
expression (`rows[1].v`). A subscript on an element of a file-scope array of
containers. Parameters without a name in a function that takes a reference.
Default arguments that are objects, on constructors and members, and
constructors told apart once they are counted. Static members that are
arrays, are reached through an object, or are inherited; overloaded static
members. A literal assigned through a call that answers a reference (`u.at(2)
= "s"`). An overload reached by a pointer or reference to a derived class,
and `c ? new Kid : new Base`. A name that an earlier function also uses for
a parameter or a local of its own is no longer mistaken for that one.

Function templates over the containers with more than one parameter:
`template <typename K, typename V> void show(const std::map<K, V> &m)`, and
the same for a set, a pair and an unordered map, work out `K` and `V` from
the call, and a loop over `m` in one walks it by its iterators. A function
that takes a pointer to a function after an object - `int fold(M m, int
(*f)(int, int))` - and one function handed both to such a parameter and to a
`std::function` in a single statement.

**C.** A named `const` integer stands where a constant is asked for - a
`case`, an array's length, another constant - and `atexit` takes as many
functions as it is given.

**Python (`compile-capi`).** `super()` and `__class__` mean the class a
method was written in when that class is made inside a function or another
class, is replaced by its decorator (`dataclass(slots=True)`), or has its
name bound to something else. Names in a class body are looked up where
Python looks: the class, then the module, then the builtins, also after a
`del` and inside an `if`, a loop or a `try`. `except E as name` and `del
name` leave the name unbound, for a closure that reads it as well. `match`,
`await` and `yield` may stand anywhere in a generator or a coroutine, inside
a pattern's guard, a handler or a `finally`. A generator, and a function an
exception leaves, let go of what they held at the point CPython does.
`globals()` and `dir()` list the program's names and none of the compiler's.
Two leaks are gone: a class with a base, made inside a function, was never
freed, and a closure that raised was kept with everything it held.

**Speed.** Translating C++ takes about a third of the processor time it did
on a large file: patterns are compiled once rather than each time they fall
out of a small cache, and a question about the word before a call reads that
word and not the whole file ahead of it. The C written is the same, and is
now the same on every run: a temporary's name used to depend on the
interpreter's hash seed. In a compiled generator a plain `yield` takes about
28% less time, `yield from` about half and `await` about 15% less. All three
are still well behind CPython's own, which are more than ten times faster.

Still refused by name: a class with both a copy and a move held in a library
container, a parameter that is a reference to an array of objects, and `c ?
&kid : &base` on two classes.

2720 tests; 1107 programs against clang++ on the host, and 5 more with no
reference; 15 projects; 7206 builds across six targets; 152 Python programs
against CPython through `compile-capi`, and 20 C programs against clang.

### 0.9.13 - what the last round refused

The note below ended each language with a list of what was refused by name.
This is those lists, done.

**Python (`compile-capi`).** *`__code__`.* A compiled function has no
bytecode, so there is no code object that is it. It now carries a
description of itself - its parameters, its local names, the names it
shares with the scopes around it, and whether it is a generator, a
coroutine or an async generator - and the first time `__code__` is asked
for, that description is compiled into a real code object with the
function's name, qualified name and first line. So `co_argcount`,
`co_kwonlyargcount`, `co_posonlyargcount`, `co_varnames`, `co_freevars`,
`co_cellvars` and the kind flags in `co_flags` are what CPython gives, and
everything that reads them works: `inspect.isfunction`,
`isgeneratorfunction`, `iscoroutinefunction`, `isasyncgenfunction`,
`getfullargspec`, and `isinstance(f, types.FunctionType)`. The body is not
in it: `co_code` and `co_consts` are those of an empty function, and the
program's source is still not in the executable. Assigning to `__code__` is
refused when the assignment is reached, since the body is machine code and
would not change. A function a decorator writes on - `functools.wraps`,
`abstractmethod` - says it is a function too, and copies as itself.

**C.** *Arrays whose length is worked out as the program runs* - `int
a[n]`, `double m[rows][cols]`, a parameter `int m[n][k]`, `sizeof a` - are
given their room when the declaration is reached and give it back when the
block ends, a loop's on every turn; `goto` and `longjmp` leave them as C
says. *`<setjmp.h>`*: `setjmp` and `longjmp`, saving and restoring the
registers a call must keep, on ARM64 and x86-64. *`long double`* is
accepted with the format of `double` on every target - which is what it is
on ARM64 macOS and on Windows, and fewer digits than x86-64 Linux gives it.
`_Noreturn` and `<stdnoreturn.h>` are read, and `atexit` exists: what it is
handed runs, last first, at `exit` and when `main` returns.

**C++.** *A class with both a copy and a move.* Which one a line runs is
read off the line: `T b = std::move(a);`, `b = std::move(a);`, a member or
base built from a moved one, `return std::move(x);`, a returned parameter
or local that is not built in place, a temporary assigned, and an argument
handed to a function taking the class. A moved `const` object is copied, as
C++ says. A temporary handed to a parameter taken by value is the
parameter, with no copy between. Still refused by name, because the line
that moves is written for a type it does not know: a move into a library
template (`v.push_back(std::move(x))`), and such a class as a template
argument.

*A `const` and a plain method of one name with different bodies.* The call
is sent to the one the object's constness chooses - read from the
declaration of a local, a parameter, a member, a global, what a call
answers, or `this` inside a `const` method - and refused by name where that
cannot be read.

*Pointers to functions and classes.* A pointer to a function that takes or
answers a class - a typedef, a table of them, a parameter, a member - is
called with the room for its answer handed over like any other call. A
template parameter is matched against a function pointer's type: `template
<class R, class... A> R call(R (*f)(A...), A... a)`. A function template's
default argument is used where no call argument settles the parameter.
`using ns::f;` names the one function it names where two namespaces
declare it.

2718 tests; 1034 programs against clang++ on the host, and 5 more with no
reference; 15 projects; 6774 builds across six targets; 137 Python programs
against CPython through `compile-capi`, and 30 C programs against clang.

### 0.9.13 - every kind of function, in all three languages

Programs written to use each kind of function a language has - one kind at
a time, compared with CPython, `clang` and `clang++` - found these.

**Python (`compile-capi`).** *A compiled function is a function object.* It
was a built-in: no `__dict__`, so `f.cache = {}` and everything
`functools.wraps` writes failed; `__qualname__` was `tuple.f` and
`__module__` was `None`; there was no `__defaults__`, `__kwdefaults__`,
`__closure__` or `__globals__`; and `Class.method = f` made an attribute
that was never handed the instance. Each compiled function is now an object
of a type named `function`, made at start-up, which holds a dictionary, the
names Python shows, the defaults, binds as a function binds and calls the
compiled body with the caller's own argument array. A lambda's name is
`<lambda>`. A generator, a coroutine and an async generator say that is what
they are.

*A name read before it is bound is an error.* A local read above its own
assignment was looked up in the module and the builtins, and reported as an
undefined global. A closure called before the function around it had bound
the name it reads was handed `None` and went on - silently wrong. Both now
raise what Python raises, with its wording, and `del` of a name a closure
shares empties it again.

*Arguments.* A call passing a keyword to a function that can take none -
`def f(*args)`, `def f()` - was accepted and the keyword dropped. A direct
call with the wrong number of arguments stopped the build, where Python
raises `TypeError` when the call is reached. A missing keyword-only argument
was called positional, and one argument too many "were given".

*Functions of numbers.* A module-level function that only does arithmetic,
compares, loops and calls others like it is also written as a C function
over machine integers and doubles. The ordinary function tries it first
when every argument is an `int` that fits, and takes over from the top if
it overflows, divides by zero or recurses too far - which it can do because
such a function changes nothing. On the grid below the function-call row
went from 113 ms to 33, against the interpreter's 153.

**C.** *Compound literals* - `(struct P){ 1, 2 }`, `(int[]){ 1, 2, 3 }`,
`&(int){ 5 }` - are objects of the block they stand in. *`vprintf`,
`vfprintf`, `vsprintf` and `vsnprintf`* exist, on a formatter in `<stdio.h>`
that reads its format as the program runs; `printf`, `fprintf`, `sprintf`
and `snprintf` use it too when their format is not a literal, which was
refused. *`qsort` and `bsearch`* exist. `int f();` followed by the
declaration that says what it takes is accepted. A parameter written as an
array may have any bound C allows: `int a[n]`, `int a[static 3]`. A string
that fills a `char` array may wear braces.

**C++.** `auto f(int a) -> double` is read as the function it declares, so
its calls have a type. `[=, &total]` and `[&, count]` capture as written.
`return { 1, 2, 3 };` from a function answering a `map` or a `set` fills
it. `return c ? f() : g();` and `x = c ? f() : g();` compile where a side
can throw. Two namespaces may declare the same function. A function
template's default argument is accepted where the call always settles the
parameter. A call through a pointer to a function or to a member function
has a type, so it can be printed; `using Op = int (*)(int);` is the typedef
it means. A literal with a suffix the program declares - `2_kb`, `"hi"_s` -
is the call to its `operator""`. `int f(int x) try { ... } catch (...) {
... }` is a function whose body holds the `try`.

*Through a container of smart pointers.* `shapes[i]->area()` and
`shapes[i]->width` on a `vector<unique_ptr<Shape>>` were left as an arrow
on an object, which C refused: the element's own `operator->` is now what
the arrow means, and a virtual method goes through the object's table. The
same call where it answers an object - `cout << shapes[i]->name()`, or
`string s = r->name();` on a reference to a `shared_ptr` - is handed room
for its answer. `new Rect(*this)`, which is how `clone()` is written, copies
with the copy C++ writes for a class whose author wrote none.

2717 tests; 1018 programs against clang++ on the host, and 5 more with no
reference; 15 projects; 6672 builds across six targets; 135 Python programs
against CPython through `compile-capi`, and 13 C programs against clang.

### 0.9.13 - where a value waits, and what a call costs

The ARM64 code generator was a stack machine: push the left operand, work
out the right, pop. Correct for any expression, and five instructions and two
memory accesses around every operator. A loop adding up an array ran at a
twelfth the speed of the same loop from `clang -O0`, and since C, C++ and
`compile-capi` all end in this generator, all three paid.

*Operands wait in registers.* When working out the other side calls nothing,
the first waits in one of six registers and nothing touches the stack. A
constant that fits goes into the instruction. A comparison's flags are what
the branch reads. A local whose address is used only to load and store it
lives in a callee-saved register for as long as it is live, and one that only
ever holds a `double` lives in a floating-point register, so a floating-point
loop no longer moves every value through an integer register and the frame.

*A call to a function that is one expression becomes the expression.* A C++
program is made of functions that do almost nothing - `size()`, `operator[]`,
`std::less`, the function a map calls to find a node's key. Each was a call
around one or two instructions of work. A function whose whole body is
`return expression;` is now written into its caller when neither it nor the
arguments call anything, so no order of evaluation can be seen to change. It
is done on the IR, so every target gets it.

*`return make(x);` builds one object.* It was a temporary, a copy of it into
the caller's room, and its destruction. That is not what the statement means:
C++ says the object is built where the caller wants it, and a class whose
copy constructor prints showed two copies `clang++` never makes. For a class
holding memory each such return was also an allocation, a copy and a release;
`std::to_string` is two functions deep and did it twice a call. It now does
none, and writes its digits into the string once instead of a character at a
time. The same holds where the answer is converted on the way back -
`return item;` from a function answering `optional<Item>`, or a class built
from what was returned - which made one object too many, and showed it when
the copy constructor printed.

*The allocator's lock.* Every `malloc` and `free` took a lock with a
compare-and-swap loop even in a program with one thread. It is a single swap
now, tested before it is tried; a small block's size class is found without a
call; a reused block is cleared a word at a time. A `malloc`/`free` pair went
from 40 ns to 20, where the system's is 17.

*`compile-capi`: a number that is looked at.* A name the analysis cannot
prove is always an `int` or always a `float` - a parameter, mostly - used to
take the slow path through the C API for every operation. The compiled code
now looks: if the object is exactly a `float` or an `int` that fits, the
arithmetic is done on the machine value and the slow path is the other arm.
Which offset a float's value sits at is found at start-up by asking one,
rather than assumed from a header.

*`freeze`: bytecode is carried.* A bundle carried source only and ran with
bytecode writing off, so every start compiled every module it imported. The
bundle now carries `.pyc` files written for the interpreter it ships; a
program importing a dozen standard-library modules starts in 42 ms where it
took 170.

Milliseconds for a whole run, start-up included, best of nine, on an Apple
M4. Each row is one program written three times - Python, C, C++ - and every
column printed the same answer.

| workload | CPython | `freeze` | `compile-capi` | py2bin C | py2bin C++ | `clang -O0` | `clang++ -O0` | `clang -O2` |
|---|---|---|---|---|---|---|---|---|
| print one line | 12.6 | 16.7 | 10.0 | 1.6 | 1.4 | 1.4 | 1.4 | 1.3 |
| integer loop | 790.7 | 786.5 | 135.0 | 67.1 | 66.3 | 67.6 | 67.0 | 52.2 |
| function calls | 135.2 | 139.9 | 112.6 | 9.4 | 9.1 | 9.3 | 9.4 | 5.2 |
| float loop | 407.9 | 401.0 | 56.1 | 13.7 | 13.8 | 13.1 | 13.0 | 7.1 |
| sieve over an array | 361.5 | 368.4 | 297.0 | 14.7 | 25.4 | 18.0 | 44.8 | 10.6 |
| a million `to_string` appends | 69.5 | 73.0 | 46.9 | 6.6 | 36.7 | 27.4 | 21.6 | 26.5 |
| a map filled and read | 137.6 | 140.8 | 97.9 | - | 113.1 | - | 94.5 | - |

`freeze` carries the interpreter and runs at its speed, a few milliseconds
of unpacking behind it. `compile-capi` is ahead wherever the work is numbers
and close to the interpreter where it is objects. C and C++ are level with
`clang -O0` on loops and calls. The C++ string row is slower than
`clang++` because every `std::string` here is on the heap, short or not, and
the map row because `std::unordered_map` is an ordered tree.

2698 tests; 1003 programs against clang++ on the host, and 5 more with no
reference to compare; 15 multi-file projects; 6588 builds across the six
targets, none failing. The Windows and Linux binaries were built and not
run.

### 0.9.13 - what the last four gaps were

The list of what C++ py2bin refuses had four entries a program meets early.
Each is now translated, and each program written to find the edge of it
agrees with `clang++`.

*An operator that throws.* `a + b` where `operator+` can throw was refused:
the exception pass tests a flag after every call, and an operator's use is
not spelled as one. Such an operator is given a name and each use is written
as the call it is - binary, compound, unary, postfix, `->`, unary `*`,
conversions, operators written as free functions, ones reached through a
base, a virtual or a template, and chains like `x + y + w`. The operands'
temporaries live to the end of the statement they were written in, so
destructors run in the order C++ gives. Five things came out wrong on the
way and were not operators at all: `x.plus(y).plus(w)` never tested the
second call; `r[0].set(1)` tested the subscript and not the method; the same
throwing call written twice in a statement was declared from the first one's
temporary. Still refused by name: a throwing `&&`, `||` or `,` (their right
side would always be evaluated), a throwing `>>`, and a throwing `<<` used
where it is not a statement of its own.

*An unnamed namespace in two files.* Every file of a program is one unit
here, so `namespace { int count; }` in `a.cpp` and again in `b.cpp` was one
`count`. Each name an unnamed namespace declares that another file also
declares is now respelled per file: functions and their overloads, variables,
classes with their static members and out-of-line methods, enums and their
enumerators, typedefs, templates, and unnamed namespaces nested in named
ones.

*What watches and what is held.* `std::weak_ptr` - `lock()`, `expired()`,
`use_count()`, a cycle broken by one, a cache of them - and with it the
block a `shared_ptr` shares: `enable_shared_from_this`, and a `shared_ptr`
that remembers how to destroy what it was built from. A `std::string` built
from a `std::string_view`. A `std::function` held in a member, a pair, a map
and a vector, and one that calls itself.

*Generic lambdas, bindings, and classes inside class templates.* A lambda
whose parameters are `auto` is written once per set of argument types it is
called with, and can now be handed on - to a template of the program's, to
the algorithms, held by a class template - and may capture. Structured
bindings take an array, and every shape of member: references, unsigned and
narrow members, nested aggregates. A class or an enum nested in a class
template is written with each copy of the template. Refused by name: a
binding of a bit-field or of an array member, a generic lambda taking a
pack, and a static member of a class nested in a class template.

### 0.9.13 - who an executable says it is from

Every Windows executable py2bin wrote named `python-to-binary` as its
company, and there was no way to say otherwise. `--publisher NAME` says
it:

    py2bin freeze app.py --target windows-x86_64 --onefile --publisher "Example Studio" -o dist/app.exe
    py2bin compile-capi app.py --target windows-x86_64 --publisher "Example Studio" -o dist/app.exe
    python3 build.py app.py --target windows-x86_64 --publisher "Example Studio"
    python3 build.py app.cpp --target windows-x86_64 --publisher "Example Studio"

and `py2bin make` takes it too. It is the `CompanyName` of the version
resource, which is what Explorer shows as Company and Task Manager's
start-up list as Publisher. A C or C++ program built through `build.py`
had no version resource at all and is given one when a publisher is
named. Where what the program carries is folded into one file, that file
is a new executable around the program, so it is said there as well -
otherwise the program inside would name its publisher and the file
somebody is handed would not. An interpreter carried beside the program
keeps saying Python Software Foundation, which is true of it.

Two things it is not. It is not a signature: the publisher Windows names
when it asks whether to run a downloaded program is read from an
Authenticode certificate, and an unsigned executable is from an "Unknown
publisher" there whatever its version resource says. And it is Windows
only - a target with nowhere to say it is told so rather than passed
over. `py2bin cc` does not take it yet.

**And the rest of what it says.** A publisher is one string of several,
and the others were fixed too: the product and the description were the
program's file name, the version was 1.0.0.0, and there was no copyright
line. Each has an option, on the same commands and on `build.py`:

| option | the string | where Windows shows it |
|---|---|---|
| `--publisher NAME` | `CompanyName` | Company in Explorer; Publisher in Task Manager's start-up list |
| `--product NAME` | `ProductName` | Product name, in a file's Details |
| `--description TEXT` | `FileDescription` | the name Task Manager gives the running process |
| `--app-version N.N.N.N` | `FileVersion`, `ProductVersion`, and the four numbers beside them | File version, Product version |
| `--copyright TEXT` | `LegalCopyright` | Copyright, in a file's Details |

    python3 build.py app.cpp --target windows-x86_64 \
        --publisher "Example Studio" --product "Example" \
        --description "Example editor" --app-version 2.1.0 \
        --copyright "(c) 2026 Example Studio"

What is not given stays what it was. A version that is not up to four
numbers of at most 65535 each is refused before anything is built: the
resource holds four 16-bit numbers, and one that did not fit would have
been written as something else. `OriginalFilename` and `InternalName` are
the name the file was built under and are not offered.

**`build.py --help` says what a build does.** It listed nine options in
nine lines. It now groups them - any program, a Python program, a C or
C++ program, what a Windows executable says of itself - and goes on to
what no one-line description holds: that every source beside the one
named is part of the program, that a `static` name stays one file's,
what C++ is translated and that the rest is refused by name, which
folders are searched for headers unasked, what is carried and folded in,
and worked examples for each kind. A test holds the help to the options:
one that is taken and not explained fails it, and so does the reverse.

Twelve new tests. Each route was built for windows-x86_64 through
`build.py` with all five given and every string read back out of the
file by walking its resource directory - with CJK characters and a
copyright sign in them. None of these executables was run or looked at
on Windows.

### 0.9.13 - what is left of an exception, and what C99 braces say

The list of known gaps had one line that mattered more than the
rest: *a thrown object's destructor never runs.* Following that
one turned up three more that were wrong without saying so, two in C++ and
one in C. This is all of them, and three limits that are not limits now.

**Wrong, silently, and now right.**

- **The exception object was never destroyed.** `throw Err(1);` copies the
  object to the heap, and nothing ever took it apart: its destructor's
  output was missing and its storage was never handed back. A handler holds
  what it was entered with now, in an object of its own, and that object's
  end is the exception's - reached however the handler is left: off its
  end, by `return`, `break` or `continue`, or by a *different* exception. A
  rethrow keeps it. This is the same machinery that ends any local, which
  is why every way out is covered and none was written by hand.
- **`throw;` after a `try` inside the handler rethrew the wrong thing.** A
  handler that catches something else on the way - `catch (int n) { try {
  risky(); } catch (double) {} throw; }` - left the inner exception's type
  in flight, and the outer handler was chosen by it. A bare `throw;` puts
  back what its own handler holds.
- **`cout << "at " << v.at(9)` threw with nothing printed**, and a call
  that prints ran before the text written to its left. A call that can
  throw is lifted to a statement of its own, ahead of the statement it was
  in - which, in a chain of `<<`, is ahead of everything C++17 says is
  evaluated first. The chain is cut in front of each such operand, so what
  is lifted is lifted over text that has already been written.
- **`int get(int i) const { return v.at(i); }` died where `at` threw.**
  `return f(x);` is left alone when the exception is leaving the function
  anyway - but `at` answers a reference, the function a value, and the
  value was read through a reference to nothing before any caller could
  look. That shape is tested before the read now.
- **In C, `struct s x = {1, 5, 17, 9};` with two bitfields in the middle
  stored 0 and 9 in them and nothing in the last member.** Bitfields that
  share a storage unit are written by one store; the second was then
  visited again, took the *next* member's value and wrote the unit over.
  And where the braces stopped partway through a unit, the zero-fill for
  the rest began at the unit and took the written half with it. An
  automatic struct's bitfields may also be given values that are not
  constants, which was refused.

**Refused, and now built.**

- **`std::string third();` ahead of `main`.** Empty parentheses at file
  scope declare a function - that is why an object built with no arguments
  is written without them - and this was read as an object and handed to a
  constructor at the top of `main`. A function answering an object,
  declared first and defined after `main` or in another file, did not
  build.
- **Designated initializers.** `{ .y = 2, .x = 1 }`, `{ [BLUE] = "blue" }`,
  `.at[1].y = 9`, a union's `{ .d = 1.5 }`, an array sized by its largest
  index, a value following a designator, and all of them nested. C99 added
  them and C written since uses them for every table of names and every
  options struct; py2bin's C stopped at the `.`. A list that uses them is
  rewritten once as the list without them, in declaration order with zeros
  where nothing was named, so nothing below the rewrite knows.
- **An `operator<<` of the program's own whose body can throw** - one that
  prints an object through a checked accessor. It was refused with C that
  was not C (`return &(*(public: ostream *)0);`, an access label read as
  part of the return type), and with that fixed it ran on after the
  exception into a stream that was not there. Each insertion is a statement
  with a test after it where the file has such an operator.

**Three limits that went.**

- **Two files may each have a `static helper`**, in C and in C++. py2bin
  has no linker and joins a project's files into one translation unit,
  where two private functions of one name were one name defined twice - in
  C++ refused with "C++ would not accept that either", which it would.
  Where a `static` name of one file meets a file-scope name of another, the
  private one is respelled in its own file before the files are joined -
  every use of it, and not a member of the same name or a name after `::`,
  which belong to something a header may have given to both.
- **`compile-capi --find-assets`** reads the program for the files it
  opens - a page handed to a window, a path built from `__file__` - and
  carries each as `--include` would. `py2bin make` already did; a build
  typed out by hand had to name them.
- **The diagram at the top** shows the three routes it left out: `py2bin
  compile`, a shared library named with `--library`, and `py2bin cc`
  stopping at the executable.

**What is still so.** The Python and the C of one application are two
executables in one bundle, not one image. A system header is never read.
`sys._getframe(0)` inside a compiled function is its module's frame. A
name two C++ files each put in an unnamed namespace still meets - only
`static` is respelled. An operator other than `<<`, a call and a subscript whose body can throw is
still not followed. None of this round's Windows or Linux binaries has
been run on the machine it is for.

2576 tests; 972 programs against clang++ on the host, and 5 more with no
reference to compare; 13 multi-file projects; 6402 builds across the seven
targets, none failing. The Windows and Linux binaries were built and not
run. SidecarBridge builds to `main.exe` as before (68 `__stdcall`), its
generated C differing only in the numbering of three temporaries.

### 0.9.13 - what a call is handed

The forty idiomatic programs again, from where the last round left them.
Most of what stopped them this time was a call: what it is handed, and
what it hands back. Four things were wrong without saying so.

**Wrong, silently, and now right.**

- `int a = -1, b = -1, c = -1;` puts no type in front of `c`, and the
  reader that finds a name's declaration looked for one with a type in
  front. It found a `char c;` inside one of py2bin's own headers. So `in >>
  c` was handed a temporary converted from that `char`, the read went into
  the temporary, and `c` kept the value it started with. A name declared
  after a comma is now found where it stands, and the nearest declaration
  above the use is the one that answers.
- `file >> n` at a word that is not a number read the word, called it 0,
  and reported nothing wrong: `12 x 7` read as three integers. A number is
  read from the characters a number is written in and no others; anything
  else fails the stream and stays where it was.
- A read that fails stores 0 (C++11), and a read on a stream that has
  already failed, or ended, stores nothing. The string streams left the
  variable as it was in the first case and went on reading in the second.
- `Rect copy = *static_cast<Rect *>(&b);` - a copy of an object's base
  part, read through a cast - was the bytes of the base part and nothing
  else: the derived object's table pointer came with them, so a virtual
  call on the copy ran the derived method, and the copy was never
  destroyed. It is copied as the class it is declared as, and destroyed
  at the end of its block. This one sat behind a refusal until this round.
  `catch (Err e)` is the same shape underneath - a copy read through a
  cast of what is in flight - and its copy is destroyed now as well; the
  thrown object itself still is not, which is open.

**A virtual method that takes a reference.** `virtual string pad(const
string &s, int n) const` was refused wherever it appeared - the prototype
its table is built from kept the `&` - and no program in the corpus had
one. Now: the prototype; a literal handed to a `const string &` through the
table, for which a string is built and taken apart; an element or a
dereferenced pointer handed by reference; a number bound to a `const double
&`, of that type or converted to it; `return s;` from a method answering a
copy of its reference parameter.

**A base's method, named.** `"square(" + Rect::name() + ")"`, `string
inner = Shape::name();` and `Rect::name().size()`: the call C++ does not
send through the table answers an object like any other and is given room.
A base's member is read as the derived class's own, with `this->` or
without, where its type is asked.

**A literal on the left.** `"a" + names[1]`, `(fresh ? "new " : "restock
") + sku`, `"[" + label + "]"` where `label` is inherited.

**An operator with a number on the left.** `Vec2 operator*(double k,
const Vec2 &v)` cannot be a member of a `double`, so it is a function with
a name and `2.0 * a` a call of it - where the number is one operand, with
nothing in front of it that binds as tightly. `x * 2.0 * v` is left for
the C stage to refuse.

**A list for an answer.** `return {a.x + b.x, a.y + b.y};` from a function
at file scope - an aggregate, a class with a constructor, a vector. A
member could already.

**Constructors.** `using Animal::Animal;` writes the base's constructors
out as the derived class's. `constexpr Version(int a, int b)` is a
constructor. `Bird() : Animal("bird", 2)` builds the string the base asks
for.

**The library.** `pair<string, int> p = *it;` on a map's iterator: the
star is the iterator's own, and the copy is of what it answers. A vector
built from a map's `begin()` and `end()`.
`graph["a"].insert("b");` - a method answering an object, on what a
subscript reaches. `clear()` and `bad()` on a string stream.

**What is still refused**, each by name: a `string` built from a
`string_view`; a class nested in a class template (`List<T>::Node`); a
`function` member filled from braces; a structured binding to a function
pointer, called; a brace list pushed into a vector of a struct with an
`enum class` member; and the rest of the last round's list.

Run whole before the push, the corpus refused one program that had built
before: `t.names[0] + "+" + t.names[1]`, where `names` is an array of
strings in a struct. The new rule for a literal on the left asked what a
container's subscript answers, and a plain array is no container. The
whole subscript is asked now, so `"a" + s[1]` on one string stays the
character it is. Two tests that quoted the old text of a `catch` by value
were brought up to date. None of this round's Windows or Linux binaries
has been run on the machine it is for.

2531 tests, 965 programs against clang++ (and 5 with no reference), 12 projects, 6348 builds across six targets. SidecarBridge rebuilt to `main.exe` from a clone, its unit differing only in the stream library. `compile-capi` was changed in the notes above this one, each pushed and checked on its own.

### 0.9.13 - a generator inside a method

Three things reported from the same PDF editor, once it built and ran.

**`self` in a generator expression was the generator.**

    class Codec:
        code_len = 2
        def encode(self, codes):
            return b"".join(c.to_bytes(self.code_len, "big") for c in codes)

answered `AttributeError: '_py2bin_gen1__py2bin_ge1' object has no
attribute 'code_len'`. A generator is compiled as an object with a method
that runs it, and that method has a `self` of its own. A generator that
took `self` as a parameter had it renamed; one that only *read* the
`self` of the method around it - every generator expression in a method,
and every generator or coroutine defined inside one - did not, and read
its own machine. The name is handed in and renamed like the other.

The same reading found what sat beside it. A function, lambda or class
made inside a generator or coroutine reads the generator's names where
they are kept - on the suspended object - so `lambda: total` sees the
value `total` has when it is called, not when it was made, and `nonlocal`
writes back. A default (`lambda v, k=k: v + k`), a decorator and a base
class are evaluated in the generator's scope. A `def`, `class` or `import`
written in a generator is still bound after the next `yield` or `await`;
it was a C local before, and gone. A function made there may call itself.

**A source a package opens by name stays a source.** A bundle carries
bytecode in place of each `.py`, which `import` cannot tell apart and
nothing else can miss. OpenCV misses it: `cv2/__init__.py` joins its
directory to `'config.py'` and `'config-3.py'`, asks whether the path
exists and executes what it reads, so the app stopped at `OpenCV loader:
missing configuration file: ['config.py']`. Two things are now read from
the carried files themselves, and no package is named: a file whose name
is not an identifier cannot be imported under any spelling, so it is left
as it is; and a string in a package's code that ends in `.py` and names a
file of that package (a `{}` in it standing for anything) keeps that file.
For what no reading finds - a name built at run time, `inspect.getsource`
- there is `--keep-source`: the carried packages keep every `.py`, with
their bytecode in `__pycache__` where the interpreter looks, so nothing is
compiled again at each start. The standard library is not included.

**`--prune-unused` read only the top of the program.** It walked the
imports of the entry and of the files beside it. A program laid out in
packages has most of its imports further down, so `import sqlite3` in
`app/store/db.py` was seen by nobody, and the bundle came out without
`sqlite3` or `_sqlite3`: `ModuleNotFoundError` at the first query. Every
module of the program that is compiled into the executable is read now.

**And `cv2/config-3.py` was never copied in the first place.** What is
left behind when an installation is copied includes `config-*`, which is
`lib/python3.12/config-3.12-darwin` - a directory of static libraries for
building extensions. The same list was held against every file of every
carried package, where OpenCV's `config-3.py` matched it, so the file the
loader reads was dropped before any of the above could keep it. The names
that describe the installation's own layout apply to the standard library
only now, and only to directories. Reported against opencv-python-headless
5.1; checked here on a package that loads its configuration the way
`cv2/__init__.py` does, carried with `--bundle-site` into an app and run -
not on OpenCV itself.

Six new programs against CPython on the host, 125 in all, and 468 unit
tests; a real `.app` with `import sqlite3` two packages down was built with
`--prune-unused` and run, with and without `--zip-stdlib`. Built for
darwin-arm64 only this time: the other targets were not built or run. The
two-run memory check finds no leak in a generator that makes closures.

### 0.9.13 - a worker process

**A program that starts worker processes can be one.** `multiprocessing`
starts a worker - under `spawn`, the only way on Windows and the default
on macOS - by running `sys.executable` again with `-c "from
multiprocessing.spawn import spawn_main; spawn_main(...)"`. An interpreter
runs that command. `sys.executable` in a `compile-capi` program is the
program, which looked at none of it and ran itself again from the top;
each copy started its own workers, and the number of processes grew until
the machine stopped.

A program that imports `multiprocessing` or `concurrent.futures` now looks
for that command when it starts:

- the resource tracker's is run at once, in place of the program;
- a worker's is run after the program's modules - it is asked to run a
  function named by the module it is in, so that has to exist - with the
  entry module called `__mp_main__`, as Python calls it there. That is
  what makes `if __name__ == "__main__":` false in a worker;
- a program with no such guard gets Python's own `RuntimeError` about
  starting a process while bootstrapping, not a worker that starts
  workers.

`Pool.map` over a function, over an instance with `__call__` and a bound
method, an exception raised in a worker, `Process` with a `Queue`,
`ProcessPoolExecutor`, and functions defined in an imported module answer
as CPython does, and nothing is left running. A program that imports
neither package is unchanged and pays nothing.

Not covered: a library that starts processes its own way (`loky`, behind
`joblib`) or a program whose only use of `multiprocessing` is inside a
package that is not compiled with it - nothing there says to look. And
only macOS has been run: on Linux `sys.executable` is pointed at the
program for this, and on Windows the command line is asked of the system;
neither has been tried on the machine it is for.

**A closure's own name.** `sorted(boxes, key=lambda b: b[0])` ahead of
`for b in items:` raised `'NoneType' object is not subscriptable`, with
nothing refused. The loop's `b` was taken for a variable the lambda reads
before it is bound again, and made a cell; the lambda's own parameter was
rewritten with it, and read the empty cell where its argument was. What a
`lambda` or a `def` binds for itself - a parameter, or a name it assigns
without `nonlocal` - is its own: it is not counted as a capture, and is
left alone when a name of the same spelling around it does become a cell.

Two new programs against CPython on the host, built for all seven
targets; the Windows and Linux binaries were not run.

### 0.9.13 - a frame for a module

A compiled function makes no Python frame, so a `compile-capi` program
had none at all - and anything that looks up the stack for who is calling
it found nobody. pydantic does, as every model class is made:
`sys._getframe(2)` raised `ValueError: call stack is not deep enough`, at
import, for any program with a `BaseModel` in it.

What such callers want from the frame is nearly always the *module*: its
name, its globals, that it is a `<module>` and not a function. That much
is now given exactly. Each module's body - the entry's and every imported
module's - is run from one line of Python evaluated in that module's own
dictionary. That is a real frame, named `<module>`, with the module's
globals as its globals and its locals, under everything the body does.

- `class M(BaseModel): a: int` builds, validates and dumps as it does in
  CPython - forward references, a model made inside a function, a model
  in an imported module, `model_validate_json` (pydantic 2.14.4, by hand:
  it is not a dependency of the tests).
- `collections.namedtuple`, `typing.NamedTuple`, `Enum` and `TypeVar` find
  the module they are made in, which is what they are pickled by.
- `warnings.warn` has somewhere to say it was called from.

A failure in a body does not travel through that line - it would gain a
traceback entry for a line the program never wrote. It is set aside and
put back once the frame is gone, so what an uncaught error prints, and
the exit status, are what they were.

**What it is not.** A compiled *function* still makes no frame. Inside
one, `sys._getframe(0)` is the frame of the module whose body is running -
the entry's, once the imports are done - not the function's: its
`f_code.co_name` is `<module>` where CPython says the function's name, and
`sys._getframe(1)` is still not deep enough. A named tuple made by a
function of an imported module, after the imports are done, is told it is
in `__main__`. A program that reads its own callers' frames is not served
by this; a library that asks which module it was called from, at import,
is.

**A constant that ends a comment.** Each constant a program uses is noted
in a C comment beside the slot that holds it, and a constant is whatever
the program wrote: `re.search(r"/Base\s*/(\w+)", ...)` has `*/` in it,
which ended the comment there and left the rest of the pattern to be
compiled as C - `unsupported character '\\'`. The two characters are
written apart in the comment. The constant itself was never wrong.

Two new programs against CPython on the host, built for all seven
targets; the Windows and Linux binaries were not run.

### 0.9.13 - a generator expression in a loop

`compile-capi` refused a generator expression written in a function's
loop: `next((x for x in xs if x == r), None)` where the loop assigns `r`
stopped with `this closure captures r, which the enclosing scope binds
again afterwards`. A genexp is a closure - it reads `r` when it is asked
for a value, not when it is written - and a capture by value would be
right for the one used at once and wrong for one kept and run later. So
it was refused. What a genexp reads and its scope goes on changing is a
cell now, as it already was for a `lambda`: both are right, and the
answer for `kept.append(x + r for x in xs)` read after the loop is the
last `r`, as it is in Python.

The same in four more places, all of them refused or wrong before:

- **One genexp inside another.** `tuple(tuple(round(v, 1) for v in p) for
  p in pts)` in a loop was refused naming `_py2bin_ge1`, a name the
  program never wrote. And where the inner one reads the outer one's
  variable - `tuple(tuple(v * p[0] for v in p) for p in rows)` - it
  compiled, outside a loop, and raised `NameError: name 'p' is not
  defined` when run. The outer one makes a cell for that variable and
  hands it to the inner one.
- **Inside a list, set or dict comprehension**, reading the
  comprehension's variable: `[sum(v * k for v in row) for k in ks]`.
- **Inside a generator or a coroutine**, reading its names. Every closure
  there is refused, because a generator's names are kept on the object
  that runs it; a genexp is handed what it reads instead. A `lambda` or a
  `def` there that reads the generator's names is still refused, by name.
- **A name a comprehension also binds** - `list(r for r in xs)` beside a
  captured `r` - keeps the two apart, as Python does.

**What only a cycle keeps alive is freed.** Measuring the above found
something larger. CPython schedules a collection when enough has been
allocated and runs it the next time its interpreter loop looks up - and a
compiled program never enters that loop by itself. A class made in a
loop, a tree whose nodes point at their parent, a generator expression
(which is a class): none was ever freed unless the program happened to
call something written in Python. `class A: pass` three hundred thousand
times held 712 MB, and holds 18 MB now. Every so many turns of a loop a
Python function that does nothing is called, which is what lets the
collector look. A loop of arithmetic on machine numbers alone makes
nothing a cycle could keep and is left exactly as it was: the same speed,
measured. A loop over objects pays one load and compare a turn.

Still open: a recursion that builds cycles without ever looping is not
counted; and a generator expression still makes its class each time it is
evaluated, which is slower than it need be.

Two new programs against CPython on the host, built for all seven
targets; the Windows and Linux binaries were not run.

### 0.9.13 - a slice among the indices

`compile-capi` refused `a[:, :n]` - how every two-dimensional numpy array
is read and written - with `Slice has no C-API translation here yet`. A
lone slice, `a[1:2]`, compiled. A subscript holding a comma is a subscript
by a tuple, and a slice inside that tuple had nowhere to go. It is the
slice object a lone one already was, built with `PySlice_New` and put in
the tuple: read, stored to, deleted, changed in place (`a[1:, 2:] += 1`),
beside `...`, `None`, a starred index or a plain number. Reported from a
PDF editor that writes it in over a hundred and eighty places.

A refusal names the file it is in. One emitter writes every module of a
program and was made with the entry file's path, so a construct refused
at line 60 of an imported module was reported as `entry.py:60:51` - in a
file two lines long. It is reported as the module it is in.

One new program against CPython on the host, built for all seven targets;
the Windows and Linux binaries were not run. The two-run memory check
finds no leak on the new path.

### 0.9.13 - what an expression is

Forty programs were written the way a C++ programmer writes them - a word
count, an inventory, an expression tree, a state machine - and built. Two
agreed with clang++. Nearly every one of the rest stopped at the same kind
of place: an expression whose type py2bin had to know and could not read.
This is what it reads now, and four things that were wrong without saying
so.

**Wrong, silently, and now right.**

- `string a = s->name();` where `name()` is virtual called the base class's
  `name` directly: the declaration was filled by the class the pointer was
  declared with, not through the table. The same call in an expression went
  through the table; kept in a variable it did not.
- `auto d = length(p);` on a free function, in a file whose headers hold a
  class with a `length()` method, was given the method's type - an
  `unsigned long` where the function answered a `double`. A function is
  answered by a function, and a method only inside its own class.
- `&(r)` on a reference to an object was the address of the pointer the
  reference is carried as. `&r` was right; the parentheses a macro writes
  around its argument made it wrong, and `(Rect *)&(shape)` read the stack.
- `std::move(first, last, out)` is `<algorithm>`'s, which moves a range.
  The name was taken off as if it were the cast, leaving `(first, last,
  out)` - a comma expression that does nothing. It is left as the call it
  is, which is refused by name.

**What a call answers.** A stream has to know what it is handed, and so
does every overloaded call. Read now: what a function from a C header
answers (`cout << sqrt(2.0) << strlen(s)`), found in the header that
declares it and not in a list; a method a base class declares (`e.what()`
on a `logic_error`); a method of the class the body is in, called with no
receiver; `got->value()` on an `optional<Item>`, which is `Item::value` and
not the optional's own; `a++` and `*o` on a class that writes them; `end -
begin` on two pointers; a member of a union.

**A name is looked up where it stands.** A block is rewritten on its own,
and what it knew of the function around it was every object the function
declares - above the block or below it. `catch (int v)` ahead of
`vector<int> v(3);` printed its `v` as the vector. A block that declares
the name means its own. And an argument's type is asked of the scopes
around the call, nearest first, in every place an overload is chosen.

**A declaration in a condition.** `if (auto got = take(2))`, `if (auto it
= m.find(k); it != m.end())`, `switch (int k = next(); k)` and `while (Node
*n = pop())` are a block holding the declaration and the statement.

**A call through a cast.** `static_cast<Rect &>(shape).name()` and
`static_cast<Derived *>(this)->impl()`: the cast of a name computes
nothing, so it is given a name of its own ahead of the statement and the
call is made on that - where the statement stands alone in a block and
does not itself set what is cast. A cast to a reference is the address,
taken as a pointer to the type asked for and read through.

**A virtual method that answers an object** is given room wherever it is
called: in a stream, as an operand, in a `return`, inside the class with
no receiver or with `this->`, and on a reference the body declares itself
(`Named &n = b; cout << n.label();`).

**An answer built from something else.** `return out;` on an `Item`, from
a method answering `optional<Item>`, builds the optional - a free function
already did. `return make_unique<Add>(l, r);` from a function answering
`unique_ptr<Expr>` asks for the constructor taking a holder of a derived
class, as a declaration does.

**A range-for over anything.** `for (auto &cell : row.second)`, `for
(const auto &i : inv.sorted())`, `for (auto &x : sorted())` inside the
class: what is walked need not be a name.

**The library.** `to_string` of a `double`. `==`, `!=` and `<` on two
vectors, by their elements - and `v[0] < v[1]` is still the elements' own.
`*o`, `==`, `!=` and `<` on an optional, against another and against
`nullopt`. A `map` of `map`s, whose default arguments have defaults of
their own. `move(x)` without `std::` where the file says `using namespace
std;` and declares no `move` itself. `function<int(int)> b = a;` copies
one. `c.alive()` on a static method. `up += (char)toupper(c)`.

**What is still refused**, each by name: a `function` built from braces
or called as a member of a pair; `weak_ptr`; a lambda with `auto`
parameters that is handed on and not called; a template the deduction
cannot follow (`distance`, `max(2.5, 1.5)` beside an `int` form, a pointer
to member as an argument); a structured binding of an array or a tuple; a
class with both a copy and a move constructor; a template that is neither
a class nor a function; `dynamic_cast<T *>(p)->m` used without keeping the
pointer.

Run whole before the push, the corpus refused one program that had built
before: a vector's new `<` was written over references to its elements, and
a reference to a pointer is not something the C stage takes, so every
`vector<T *>` stopped building whether it was compared or not. It is
written over pointers to the elements now. None of this round's Windows or
Linux binaries has been run on the machine it is for.

2496 tests, 939 programs against clang++, 12 projects, 6192 builds across six targets. `compile-capi` was not touched.

### 0.9.13 - what was refused and is not

The last note ended with a list of what was refused. This is that list,
gone through.

**A refusal names the line it is about.** One raised after the headers were
read counted its line in the pasted text, headers and all: a program of
five lines under `#include <string>` was refused on line 1093. The line is
put back where it was written, read off the text there and the lines around
it - and where two places fit equally well it is left as counted, because a
wrong line said with confidence is worse. An error from the C stage about
translated C++ is about a line of C nobody wrote, so it now says that and
shows the line.

**A template argument worked out.** `std::conditional_t<(sizeof(int) > 2),
long, short>` and `Pick<(1 > 2)>`: an argument with a `>` of its own is
written in parentheses, and every pass that reads an argument list read to
the first `>` it could see. A constant argument is folded to its value
first. `sizeof(long)` is four on Windows and eight elsewhere, and the fold
asks which.

**A variable template that is assigned.** `template <class T> T total =
T(0);` is an object for each set of arguments, which is what a class
template's static member already is - so it is kept as one, and `total<T>
+= v` inside a function template is copied like any other name.

**`10L` is a `long`.** It was read as a `long long`: `add(10L)` was copied
for the wrong type, with the wrong static - silently, and on Windows with
the wrong size. And `kind(long long)` beside `kind(long)` was "two
definitions take the same arguments", because an unnamed parameter of two
words was read as a `long` called `long`.

**A file-scope aggregate with a method.** `const Q q = {1, {5, 6}};` on a
struct that has a member function was handed to a constructor nobody wrote.
A list still a list by then is an aggregate's, and C initialises it.

**`std::vector<std::string> args(argv, argv + argc)`.** The range
constructor cast each element to the vector's type, which is not how a
string is made from a `char *`. Each is copy-initialised now, so any range
whose elements convert will do.

**`int main(int argc, char **argv)` on Windows.** Refused by name until now:
Windows starts a program with no arguments and one string to ask for. The
C runtime a toolchain links splits that string and calls `main`; py2bin has
no such library, so the same is written in C at the bottom of the unit and
the program's `main` keeps its body under another name. The splitting
follows the documented rules - quotes, doubled quotes, backslashes before a
quote - and is run here against their examples. The `.exe` itself has not
been run on Windows.

**And in C: `double a = 3;` at file scope.** An integer constant converted
and arithmetic between constants are constants (C11 6.6p8), and py2bin's C
compiler refused every one of them as "not a constant expression" - the
plainest floating initialiser a file can write. They are folded.

**And in `compile-capi`: a generator whose `for` unpacks.** `for k, v in
d.items(): yield k` was refused by name, and with it every generator
expression of the shape `sum(x * y for x, y in pairs)`. The names the
target binds are kept across the suspension like any others and the
unpacking is the assignment it always was. `first, *rest = row` inside a
generator was refused for the same reason from the other side - a starred
unpacking bound plain names only - and binds any target now. A lambda
answered `lambda` for its `__name__`; it answers `<lambda>`. And the table
said a closure capturing a comprehension's target is refused: it has not
been for some time, and gives every closure the last value, as Python does.

Still open: `type(f).__name__` and `sys._getframe()` in `compile-capi` - a
compiled function is a C function, with no frame - and a closure's
`__qualname__`. None of this round's Windows or Linux binaries has been run
on the machine it is for.

2470 tests, 904 programs against clang++, 12 projects, 5982 builds across six targets; 112 Python programs against CPython through `compile-capi`, and 672 builds of them.

### 0.9.13 - what checking it found, again

The corpus, run whole before anything was pushed, found two things this
round's first cut broke: `while (std::cin.get(c))` read one character and
went on forever, because a call answering a reference was moved out of the
loop's condition and asked once; and inside a shared pointer's own
`operator=`, `*o->count` was read as `o`'s own `operator*` rather than the
count it reaches. And a probe found one that would have been silent: a
program's own `is_same_v` beside std's read std's value, because a variable
template was not counted among the names a file declares - nor was anything
declared after a function's body, so a global there and one of the same name
in a namespace were one C variable. And the new tests, run in one process,
found that the copies one translation made of its templates were kept for
the next: building two programs in one process wrote, in the second, an
operator for a copy only the first had made. Each translation starts clean.

The stress program - thirty classes and a long `main` - took three times as
long to translate as it did in the last version. The pass that makes a
temporary for an argument bound to a reference had started asking each
argument's type, and after every temporary it made it began again from the
top of the function, asking them all again. It goes on from where the
temporary went now, and translating the program costs half as much again as
in the last version rather than three times.

The build for every machine found two more, both in a program that hands
a `const GUID` to a parameter a Windows header declares by reference. The
brace pass had learned to read a list inside a list, and so now read
`static const GUID g = {1, 2, 3, {...}}` - and wrote it back as `GUID g =
{...}`, without the words in front of the type. Without `const` the GUID was
no longer what the header's `const GUID *` binds to. That pass had always
dropped them, and `static` is the one that matters: a function's `static C
c{0};` became a new object on every call, so a counter in it counted to 1
each time, and a `static Counter c{5};` ran its constructor on every call -
silently, in the last version too. A declaration keeps its words now; one
whose members are assigned one by one is assigned on the first call only,
and one of those outside every function is refused by name, where the C
stage used to stumble on it. An array of pointers given braces, `const char
*names[2]{"a", "b"}`, is read as the array it is.

And the scanf `<stdio.h>` gained this round named a parameter `__out`,
which the Windows headers define as nothing - so `*__out = value` read `* =
value` in every program that included `<objbase.h>` first. py2bin's
filesystem header had had the same clash all along, unreached, and the
`partial_sum` `<numeric>` gained had it too. A test now reads every header
py2bin ships, collects what each one defines, and fails on any header that
declares a name another one defines.

The pass that writes `double(x)` as the cast C spells read a pointer to a
function as one: `(long (*)(void *, int))table[3]` became `((long)(*))`,
and OpenSSL's `int (**pinit)(EVP_PKEY_CTX *ctx)`, a parameter, became
`((int)(**pinit))` - SidecarBridge stopped building on the line. A
declarator with or without a name is left as written; `double(*it)` is
still a cast. Two programs this round added read `argc`, which a Windows
build refuses by name, so they did not build for Windows; they read a
global now. The unit test that translates every corpus program goes
through the entry the build uses, which declares the compiler's built-ins -
`__builtin_popcount(x)` printed through a stream needs its answer's type to
choose the `<<`. And four tests that named what the library used to write -
the old sort's helpers, a case without braces, a namespace clash that is
now two variables rather than a refusal - ask for what it writes now.

And SidecarBridge, built last, found the shape the probes had not:
`session->transfers.erase(transferID)` - a map's erase by key, through a
`shared_ptr`, inside an `if` inside the loop that declared the key. The map
this round made has three `erase`s, and the first takes an iterator and
answers one. The pass that makes room for an answer asked which one was
meant without the scopes around the block, could not read the key, and took
the first - so room was made for an iterator, and the call it became, the
one taking a key, was handed an argument it does not take. It reads the
scopes around now, and where it still cannot tell, it makes no room rather
than room for a guess. Through a `shared_ptr` the same call had been left as
C++ whenever any `erase` answered an object; it asks the one these
arguments choose. Two more of the same kind, both refused in the last
version too: a map indexed by an element of a `const char *` array -
`m[names[i]]` - was handed the element's address where it wanted a string
built from it, and `const std::string kind = kinds[n];` in a block of a
method could not see `kinds` in the method around it.

### 0.9.13 - braces and what they leave out

**A member the list does not reach keeps the value its class gives it.**
`struct S { std::string s; int n = 5; }; S x{"a"};` set `n` to 0, and so
did `P p{1}` on a struct of numbers and `P f{}`: a value written where a
member is declared was overwritten with a zero, or never written. Silent,
and in every version so far.

**A static member takes no place in the list**, and a member of a template
type - `std::vector<int> items;` - takes its own: read past, every member
after it moved up one, and the list's values went to the wrong members.

**`true` is a `bool`.** It was written `1` before anything read its type,
so `show(true)` called `show(int)` where a `show(bool)` was beside it -
silently, in every version so far - and a template called with it was
copied for `int`. As an argument, an `auto` declaration's value and a
`return`'s, it keeps its type now.

**Types read where they were not.** A member of what a method answers -
`s.at().x`, `s.where()->y` - and `-b.width()` had no type a stream could
print; `s.name()[1]` on a `const std::string &` getter indexed the struct.

### 0.9.13 - names and templates

**A name the program declares is the program's.** Flattening `std` into
the file made `std::swap` and a program's own `swap` one name, and the
program's won: `std::swap(x, y)` called it. A global named `left` was the
one `std::cout << std::left` printed - a 3, in front of every line - and
`count`, `right` and `next` beside std's of the same names were each one
name or the other. A class of the program's named `string`, its own
`make_pair` or `to_string`, `std::swap` on two strings or two vectors, and
`using std::swap;` were each refused. std's is kept apart under a name of its own
wherever C++ means it - written `std::swap`, or bare inside `std` - and the
program's keeps its name everywhere else. `using std::swap;` inside a
function means std's there.

**A function answering `auto`** has the type of what it returns: the first
`return` whose value can be read, as C++14 says, so a recursive function is
settled by its base case. In a template's copies, through a pack and after
`if constexpr`, in methods, `auto &` and `const auto &`. It was refused.

**A variable template** - `template <class T> constexpr bool small_v =
sizeof(T) < 4;` - is its value with the arguments put in, and `<type_traits>`
has a `_v` beside each trait that answers a `bool` and a `_t` beside each
that names a `type`, read off the traits it defines: `std::is_integral_v<T>`
in an `if constexpr` was refused. One that can be assigned is still refused,
by name.

**Templates.** An operator written once for every copy of a class template
- `template <class T> ostream &operator<<(ostream &, const Box<T> &)` - is
written for each copy; so is a friend operator defined inside one. Fold
expressions in all four shapes, over every operator, with a pack of
references. A template parameter with no name - `size_of(T)` - deduces like
one with a name. `(cout << a) << b`, which a fold over `<<` writes, is the
chain it is.

### 0.9.13 - the rest of the library

**`<bitset>` of any size**, one bit per position: `set`, `reset`, `flip`,
`test`, the bitwise and shift operators and `~`, `to_ulong` at the target's
width, `to_string` with its two characters, comparison, printing, and the
exceptions libc++ throws with libc++'s messages. **`<string_view>`** with
the whole `find` family, `remove_prefix`, `remove_suffix`, `substr`,
`compare` and `npos`. **`<numeric>`**: `accumulate` and `reduce` with and
without an operation, `iota`, `partial_sum`, `adjacent_difference`,
`inner_product`, `gcd` and `lcm`. A `variant` is assigned each of its
alternatives; tuples compare; `std::tie` unpacks a pair or a tuple, with
`std::ignore`, and compares in a sort.

**GCC's bit builtins**: `__builtin_popcount`, `clz`, `ctz`, `parity`, `ffs`
and `bswap` at every width, `abs`, and `__builtin_expect`, `unreachable` and
`assume`. Binary literals - `0b1011` - are numbers, and `1.5f` is a `float`.
A functional cast - `int(3.7)`, `double(total) / n` - is the cast it means.
A lambda that calls itself through the `std::function` it is stored in works,
assigned at its declaration or after.

### 0.9.13 - a tree for a map

`std::map`, `std::set`, `std::multimap` and `std::multiset` were each a
sorted array with no copy of its own. A copy - `auto b = a;`, or a map
passed by value - shared the original's storage, so a value given to the
copy changed the original, and nothing said so. Each is now what libc++
builds: a red-black tree of nodes hung from an end node, every element built
in its node and taken apart there. A copy is a tree of its own, an iterator
stays good until its element is erased, and equal keys sit side by side in
the multi containers with the newest last, as libc++ keeps them. `insert`
answers where and whether, `emplace`, `try_emplace` and `insert_or_assign`
are there, `erase` takes an iterator, a range or a key, and `find`,
`count`, `contains`, `lower_bound`, `upper_bound` and `equal_range` ask only
through the comparison. `unordered_map` and `unordered_set` are these trees
too, so they walk in order where libc++ walks in hash order.

**A walk back from the end is the walk it says.** `for (auto p =
m.rbegin(); p != m.rend(); ++p)` was written as an index loop over `m[i]` -
which on a map is a lookup by key, not the i-th element. `p->first` read
keys that were not there and put them there: a map of two printed `0 0` and
had four. A walk back is written as an index loop now only for a class with
no reverse iterator of its own - a vector, a string, a deque, an array - and
the trees and `std::list`, which has `rbegin` and `rend` now, are walked by
theirs.

**And the containers around them.** `emplace_back`, `emplace_front` and
`emplace` on vectors, lists, deques, stacks, queues and priority queues
build each element where it lives. Placement `new (p) T(args)` builds an
object or a number in storage the program owns. A structured binding of what
`insert` answers reaches the iterator's arrow: `it->second` on one was
refused. `s.erase(3)` on a set of numbers and `words.erase("b")` on a set of
strings choose the form taking a key, where the first form declared - taking
an iterator - was given room for its answer.

### 0.9.13 - what checking it found

Building it all again - the tests, the corpus, a project in four files for
Windows - found six faults before anything was pushed. Three of them printed
a wrong answer and said nothing, one of those in every version so far.

**An assignment's right side is evaluated first.** C++17 sequences `E1 = E2`,
and every compound assignment, right to left: in `return memo[n] = fib(n - 1)
+ fib(n - 2);` the recursion runs before `memo[n]` is looked up. py2bin looked
it up first, then the recursion added fifty more keys, and the value was
written where the map no longer kept it: a memoised Fibonacci printed 4.
Where the left side is reached through a subscript or a call and the right
side calls anything, the right is worked out first now.

**A lambda answers what its arms answer.** `[](int a, int b) { return a > b ?
a : b; }` was read as answering the comparison, a `bool`, so every number it
gave back was a 1. A conditional at the top of an expression is read as its
arms.

**An array of containers given lists holds the lists.** `std::vector<int>
rows[2] = {{7, 8}, {9}};` built `rows[0]` with the constructor taking a count
and a value - seven eights - where C++ prefers the constructor taking a list
whenever one fits. An element of an array of containers, sets and maps
included, is built empty and filled from its list.

**And three that were refused.** A variable named like its class -
`const std::filesystem::path path = dir / name;` - after a loop's `continue`
was destroyed at the `continue`, above its own declaration, because where a
name was declared was read as where it was first written, and `path` the
class came first. py2bin's own stream code called a parameter `__out`, which
Windows' `<sal.h>` defines as nothing, so on Windows every program including
`<iostream>` was refused; a test now asks py2bin's C headers for every name
they define as a macro and checks its C++ headers use none of them. And the
math functions taking two arguments - `fmax`, `fmin`, `fdim`, `remainder`,
`nextafter` - were Python shims taking `*values` where the vetted table says
two, which its own test caught.

### 0.9.13 - the library filled in

The containers, the numbers and the smart pointers a C++ program takes for
granted, and the readings underneath them.

**Containers as libc++ builds them.** `<deque>` keeps its elements in blocks
and `<list>` in two-way nodes, each element constructed where it lives and
destroyed when it goes - both had been assigned into raw storage - with
`splice`, `remove`, `remove_if`, `unique`, `reverse` and `sort` in libc++'s
order. `<stack>`, `<queue>` and `priority_queue` are adapters over them.
`<initializer_list>` is a header, so a brace list reaches a constructor, a
method and a function taking one, and `std::max({a, b, c})`. `shared_ptr`
counts its owners and destroys what it holds with the last - it never
destroyed it - and converts to a pointer to a base, as `unique_ptr` does.

**Numbers per target.** `<limits>` answers for the target's data model, and
`<cmath>`'s functions are the system's own - libm, and `ucrtbase.dll` for
the C99 ones on Windows. `LONG_MAX` and `WCHAR_MAX` are the target's, and
`<math.h>` has its constants. A Linux program that calls nothing in CPython
no longer asks for libpython.

**Readings that were wrong.** `this != &o` and `p == nullptr` called the
class's own `operator==`; a loop whose head built an object built it once,
before the loop; `auto &[x, y]` bound copies; `is_same<remove_reference<T
&>::type, T>` was false. Arrays of objects - two dimensions, brace lists,
array parameters - `(*p).m()`, `f()->m()` and `v[i].a.m()`, range-for over a
map or a set or a class with its own iterator, default template arguments,
`T()` for a number, a comparator built in place, and `back_inserter` were
each refused; they are read now.

### 0.9.13 - what is read and what is written

A program that printed a flag, read a number, or tested `argc > 1 &&
std::string(argv[1]) == "-v"` was the one this round was about. Most of them
were refused; a few built and printed the wrong thing, which is worse.

**`std::cin` exists.** There was no input stream at all: `std::cin >> n` was
an undeclared name. It reads as C++ reads: a formatted read skips the spaces
in front and fails where nothing of its type is there, leaving an integer
zero as C++11 says, or the end of the type's range where the number was past
it; the end of the input is the end-of-file state, and every read after a
failure fails until `clear()`. `getline`, `get`, `peek`, `unget`, `ignore`
(with `numeric_limits<streamsize>::max()` meaning the rest of the line),
`read`, `gcount`, `ws`, `noskipws`, `hex` and `setw` on a read, `while (cin
>> x)`, `while (cin.get(c))`, and the `sync_with_stdio(false)` /
`cin.tie(nullptr)` a fast program starts with. One buffer under it, filled
from standard input a block at a time - descriptor 0, or the console's handle
on Windows, where a line ending in `\r\n` is read as one ending in `\n`.

**Every stream formats every scalar the way libc++ does.** `cout` had no form
for `bool`, `float`, `short` or `long long` - so printing a flag was refused -
and no stream knew `fixed`, `scientific`, `hex`, `oct`, `showbase`,
`showpos`, `uppercase`, `left`, `right`, `internal` or `boolalpha`; a string
stream did not know `setw`. One formatting core now, and one block of `<<`
forms over each stream's own way of writing, so `cout`, `cerr`, a file and a
string stream all take the same thing and write it the same way, including
`flags()`, `setf` with a field mask, `precision()`, `width()` and `fill()`. A
`boolalpha` bool is written as the standard says, unpadded, with the width
left for what follows - which is what libc++ does. `cerr` and `clog` write to
standard error; they wrote to standard output.

**What is evaluated is what C++ evaluates.** An object a call answers - or a
temporary written in place - is made ahead of its statement, and ahead of the
statement is ahead of the left of an `&&`. So `argc > 1 &&
std::string(argv[1]) == "-v"` built a string from a null pointer and crashed,
`p && p->name() == "x"` called through a null `p`, and `c ? make(f()).v : 3`
called `f` when `c` was false. Each conditional whose skipped side makes an
object is now the `if` it means. A chain written to a stream is cut in front
of each operand that makes one, because C++17 writes `os << a` before it
evaluates the `f()` in `<< f()`; it printed `f`'s own output first. The
statement after a `case` or `goto` label is a block of its own, so what it
makes is made after the label - `case 1: std::cout << word(k);` jumped past
the string's construction and crashed in `default:`. And `P{5, 6}` written as
an operand is a `P`, where it was lifted out as a block.

**printf takes its precision from an argument.** `%.*f`, `%.*e` and `%.*g`,
and `%*.*f` - whose width from an argument the float path stored as though it
were a number written in the format, which no backend could encode. A float
formatted into a buffer had also bound the function's formatter to that
buffer: in `snprintf(b, n, "%g", x); printf("%g", y);` the `y` was written
into `b`'s count and never seen.

**Types are read as C++ writes them.** `unsigned short us` was read as a
`short`, `long long` as a `long`, `unsigned` as a type of its own, a
comparison and `sizeof` as nothing, an enumerator as nothing, and `v[0] +
v[1]` as a pointer - each of which chose the wrong overload or none. A
typedef of a fundamental type is that type to a template: `numeric_limits
<size_t>::max()` was the general copy, which answered zero, so a program that
starts a minimum at it never found one. `cin >> v[0]` read into a copy of the
element, and a reference parameter read through `(*x)` had no type.

A lambda that answers an object is still called only where it is assigned:
in an operator, or with a member taken off its answer, it is refused.

### 0.9.13 - an object built where it goes

Sixteen programs that count their objects - built, copied, assigned, taken
apart - against clang++, each about where a value comes from: a call, an
operator, a `return`, a temporary handed to a function. All sixteen differed
or were refused. Fifteen agree now, and the one left builds the right objects
with one copy clang++ does not make.

**A declaration a call fills is built by the call, once.** `V t = twice(a);`
built `t` empty with the default constructor and then had `twice` build it
again over that: two objects counted, one taken apart. `V u = a.doubled();`
and `V s = a + b;` were each a copy of the answer, and neither the copy nor
the answer was ever taken apart - no destructor, the storage kept. Each is
now one object, built by what fills it and taken apart where its scope ends.

**An answer is built in the caller's room.** `return V(k * 3);` built a
temporary, copied it into the room and took the temporary apart; C++17 says
the temporary *is* the answer, so nothing is copied, and that is what py2bin
does now. Where every `return` in a function names the same local - `V t(k);
t.x++; return t;` - the local is built in the room too, which is what
clang++ does even unoptimised. A parameter taken by value is copied in, as
before, and is now taken apart when the function ends: `V pass(V p) { ...;
return p; }` never destroyed `p`. And a local returned from a function
answering its class is copied out and then taken apart, where it was left
alive as though the caller had been handed it.

**A temporary ends with its statement.** `take(V(7)) + take(V(8))` kept
both temporaries until the end of the scope, so a program counting its live
objects saw two that C++ had already taken apart; `t = twice(a);`,
`twice(a).doubled()`, `v.push_back(twice(a))` and `a + b + c` likewise. Each
temporary is now taken apart at the end of the last statement that names it,
the last made first - except where that statement is a condition or a loop's
head, which decides what runs and may run again, or a reference is bound to
the temporary, which C++ keeps alive as long as the reference. Those still
last to the end of their scope.

**And the rest of the round.** `V t = c ? twice(a) : a.doubled();` builds
the object in the arm taken, instead of building it empty and assigning;
`V b = W(4, 5);` copies the `V` part of the `W` with V's own copy, where the
overload chooser had no rule that a `W` binds to a `const V &`. `new (room)
V(k)` named its constructor without the overload's suffix, so in any class
with a second constructor it called a function that did not exist. `int
main(int argc, char **argv)` was refused as not `int main(void)`; the count
and the vector are read where the system leaves them, on macOS and Linux, and
on Windows - which leaves neither - it is refused by name. `char **argv` had
no type at all, so `all += argv[i]` could not choose an overload. And `return
c ? l : r;` in a member answering `std::string &` copied the arm it chose into
a local and answered the local's address: `b.side(false) += "!"` changed a
copy that was already gone, and the program that did it crashed. It returns
the object the arm names now.

Three things the first cut of this broke, which the corpus caught before
anything was pushed - each silent, which is why the corpus runs at all: once
a parameter taken by value was taken apart, a map's `operator[]` destroyed
its key before looking it up, because a function answering a reference to a
class did not keep its answer across the destructors; a temporary named
inside a block lifted out of its statement was taken apart before the block
ran; and a local built in the room was written through as a reference that
nothing then followed.

Still to come: `V got = make(k); return got;` copies `got` out where clang++
builds it in the room - correct objects, one copy more. A temporary in an
`if` or a loop's condition lives to the end of the scope. `main(argc, argv)`
on Windows needs the command line split the way the system splits it.

### 0.9.13 - a handler for what was thrown

Thirty-five exception programs in idiomatic C++17 - a handler for a base, a
`throw` of a number, `std::runtime_error` with a message built from a string,
`at()` past the end - found that ten agreed with clang++, twenty-one were
refused, and four built and printed the wrong thing. Thirty-three agree now;
the two left are below.

**A handler takes what it is written for, and nothing else.** A try with one
handler took whatever arrived: `try { throw B(4); } catch (const A &a)`
inside a try for `B` ran A's handler and carried on, and the handler for `B`
never ran - clang++ prints `400` for that program and py2bin printed `11`.
Every value that was not an object went in flight as one kind, so `throw
'c'` was caught by the `catch (int x)` written before the `catch (char c)`,
and a `double` went through a whole-number word and was caught as 2 where 2.5
was thrown. Each type is told apart now. A handler for a class takes every
class deriving from it - so `catch (const std::exception &e)` is the handler
for every standard exception, as it is written to be - and a pointer to a
class takes pointers to those, found through the class's own base list,
second bases included. Anything else takes its own type. A handler that
names nothing, `catch (const E &)`, is read, and `catch (E e)` copies what
was thrown with E's own copy instead of building an E and assigning over it,
which a class without a default constructor refused. `throw E{7, 8}` is
built from its braces.

**The standard exceptions are libc++'s.** `<exception>` and `<stdexcept>`
are the two families under `std::exception`: `logic_error` with
`domain_error`, `invalid_argument`, `length_error` and `out_of_range`, and
`runtime_error` with `range_error`, `overflow_error` and `underflow_error`.
Each holds its message as a string of its own, so one built from `"negative:
" + std::to_string(v)` keeps it; before, they took `const char *` only, had
no hierarchy, and half of them did not exist. `bad_alloc`, `bad_cast` and
`bad_typeid` derive from `std::exception` and say what libc++'s say.

**The library throws what libc++ throws.** `at()` on a vector, a string, a
map, an array, a deque and a string_view, `substr`, `insert`, `erase` and
`replace` given a position past the end, a bitset's `test`, `set`, `reset`
and `flip`, `optional::value()` with nothing in it, and `stoi`, `stol`,
`stoll`, `stoul`, `stoull`, `stod` and `stof` given no number or too big a
one - each throws the class libc++ throws and says what libc++ says:
`vector`, `basic_string`, `map::at:  key not found`, `stoi: no conversion`.
Thirty of those, side by side with clang++, agree word for word. Before,
`at(5)` on a vector of two read past the end and `stoi("x")` answered 0.
Where nothing in the program could catch one - no handler for it, for a class
it derives from, and no `catch (...)` - it is what C++ does with an exception
nothing catches: terminate, which says so on stderr in libc++'s words and
aborts. Written that way a program that never catches pays nothing for it:
no function that calls `at` is one that can throw, and no flag is tested
after each call. An exception that reaches the end of `main` stops the
program with 134, the status a shell reports for an abort, where it was 3.

**Fixed on the way, each one silent:**

- The jump to a handler written in a loop body that declares no objects of
  its own took apart what the function had built before the loop. A vector
  of strings filled in the loop lost everything it held before the throw -
  clang++ prints `item0 item1 error2 item3 item4` and py2bin printed `item3
  item4` - and was destroyed twice. A scope's handlers now stop the
  unwinding whether or not it declared anything.
- A member initialiser whose constructor threw was stepped over: the
  members after it were built, the constructor's body ran, and the object
  was destroyed as though it existed. Now the members built before it are
  taken apart, last first, then the base, and nothing else - and the same
  happens when the constructor's body throws.
- A method building its answer after an `if` - `if (k < 0) { k = 0; }
  return Name(base + k);` - built the temporary at the top of the method,
  before the `if`, from the `k` it had not changed yet. A lifted block is a
  statement boundary now, as a `}` is. This one is not about exceptions.
- `delete all[0]` on an array of pointers given its pointers in a list ran no
  destructor, and `for (Shape *s : all)` over it read `delete all[2];` as a
  declaration of two elements and stopped one short.
- A function whose return type began with `const` - `const char *what()
  const`, every `const T &at() const` - was never seen by the pass that
  rewrites exceptions: a throw in one stayed C++, and a call in one to a
  function that throws was never followed by a test.
- The word that holds what is in flight was a `long`. On Windows, where a
  `long` is 32 bits, the address of every object thrown was cut in half.

And the loud ones: a method that throws could not read its own members -
`__py2bin_thrown = 1;` was read as declaring a local `n`, which hid the
member `n` - and the same reading split any `count = 0;` into a declaration
of `t`. A throw inside a lambda or an `operator[]` was never rewritten; both
are followed now, through the object that holds them, and another operator
whose own body throws is refused by name rather than left unchecked. `new
R(1)` with a constructor that can throw is lifted whole, and given back if it
throws. A function answering a reference had its result held in a pointer
and used as a value. A `try` with nothing in it that throws reached the C as
`try`. `throw ParseError{"..." + s, line}` is built one member at a time.

**<stdio.h> has its streams.** `puts`, `putchar`, `fputs`, `fputc`, `putc`,
`fprintf` and `fflush` were each a call to a function declared nowhere.
`stdin`, `stdout` and `stderr` are `FILE *`s now, `fprintf(stderr, ...)`
writes to the second descriptor, and `fflush` has nothing to do because
printf writes as it formats. There is still no `fopen`.

Still to come: the object thrown is never destroyed after its handler, so
its destructor does not run and its storage is kept. An exception nothing
catches runs the destructors on its way out of each function before the
program stops, where libc++ stops without them, and the abort is a status
of 134 rather than the signal - which is one of the two programs that do not
agree. The other gives a member array braces of its own, `Arr a{{1, 2, 3,
4}}`, which is refused. A throwing operator other than a call and a
subscript is refused, and so is `std::exception_ptr`. `<algorithm>` has no
`for_each`, `find_if` or `accumulate` yet. And declarations filled by a
call have three faults of their own, which are the next round: `T t = f();`
builds a default `t` first, a `T` filled by a method or an operator is never
destroyed, and `return T(...)` copies where C++17 builds in place.

2303 tests, 697 programs against clang++, 12 projects, 4236 builds across six
targets.

### 0.9.13 - a string as long as it is

`std::string` was a struct holding `char buf[256]`, and every operation on it
stopped at the 255th character without a word. A program building JSON a
piece at a time - twenty-nine thousand characters of it, which is what a
program sends over a socket - printed its length as `255` where clang++
prints `29428`, and what it printed as the end of the text was the
twenty-eighth of its two thousand entries. A thousand-character string was
255 long, and so was a wide string of 304. Nothing was refused and nothing
said so; the output was just short.

The string now owns its characters: storage of its own, as much as it is
given, handed back when it goes and copied when it is copied. It is copied
through the same `owning` route as any class with a copy of its own, so a
string held in a struct, a vector or an answer is copied with what holds it
and never shares its characters with the copy. What it reports is what libc++
reports.
`capacity()` is 22 until it needs storage, then grows as libc++ grows it -
twice what it had, or what is asked if that is more, as one short of a
multiple of eight - so `22 47 47 95 95 191 103` comes out of both for the same
program. `npos` is the largest `size_t`. `compare` answers the difference of
the first two bytes that differ, read unsigned: `-23` for "abc" against
"abz", as libc++ does, where a plain -1 would pass every test that only asks
`< 0`. The wide string is the same class a character wider, written out from
the same text, so the two cannot drift apart.

What the string could not do before it does now, each as C++17 has it:
`find` and `rfind` from a position, `find_first_of`, `find_last_of` and their
`_not_of`s, the common forms of `insert`, `erase`, `replace`, `append` and
`assign` - by position and count, not yet by iterator - `substr`, `resize`
with a fill character, `shrink_to_fit`, `swap`, `front`, `back`, `pop_back`,
and `stoi`, `stol`, `stoll`, `stoul`, `stoull`, `stod`, `stof` and
`to_wstring` beside `to_string`. Five programs that were refused agree with
clang++ now. A member or a form that is not written stops the build - `struct
string has no member named 'rbegin'`, or a call to a `string__compare__3` that
is not there for `compare(1, 2, "el")` - rather than being built as something
else.

**An object whose constructor threw is not taken apart.** The way out to a
handler destroyed every object declared before the throw, including the one
whose constructor threw - an object that was never built. A program counting
its live objects ended at `-3`, one destructor too many for each. An object is
now marked built where its constructor returns, in a nested block as well, and
the way out takes apart only what was built. clang++ prints `-9 0` for that
program; py2bin printed `-9 -3`.

**An argument that throws stops the call it is an argument of.** A call that
can throw is lifted out of its statement so that it can be checked before the
statement goes on. With one such call inside another's arguments, the outer
one was lifted first, and `g(f(3), f(-4))` called `g` with `f(-4)` already
thrown: clang++ counts five calls in that program and py2bin counted six. The
inner calls are lifted first now, each checked before the one it feeds.

**A reference to a pointer is bound like any other reference.** `Shape *const
&` - which is what `push_back(const T &)` becomes in a `vector<Shape *>`, and
the vector takes its elements by reference now that it copies them with their
own code - binds to the pointer where one is named, and to a temporary holding
the value where it is handed `&s` or `new Shape()`. Neither was done: a
function or a method taking one was handed the pointer where its address
belonged, and the C stage refused the call.

Smaller, found on the way: an overloaded member is chosen by the declaration
of its argument nearest above the call, where it was the last one in the
whole unit - `out.text.assign(buffer)` in `<filesystem>`, beside its own `char
buffer[260]`, was typed by a `wchar_t buffer[8]` the program declared in
another function, and no `assign` takes one. `size & ~(unsigned long)15` in a
method of a class with a destructor was read as the class calling its
destructor, because the destructor is stored under the name `~`. A function
answering `int &`, with an object to destroy on its way out, kept the answer
in C as an `int &`.

Still to come: `at()` does not throw when it is out of range and `stoi` does
not throw on text that is not a number - they go with the round about
exceptions, which also has handlers matched through a class hierarchy, the
`<stdexcept>` classes, and what happens to an exception nothing catches.

### 0.9.13 - copies that copy

Eighty one-feature programs in idiomatic C++17 - written against the language,
not against what py2bin already did - found that the corpus was shaped around
what works. Several of the failures built and ran and printed the wrong thing.
This round is the ones about copying, and one about strings.

**A copied vector shared its storage.** `std::vector<int> b = a; b[0] = 10;`
changed `a`, and so did a vector handed to a function by value, assigned, or
held in a struct that was copied: clang++ prints `1 2 3 | 10 20 | 3 30` for
such a program and py2bin printed `99 20 30 | 99 20 | 30 30`. A vector of a
class with a copy constructor of its own crashed on its first `push_back`.
The vector now owns its elements: storage of its own on a copy, each element
built where it stands with the element's own copy, assigned where one is
already there, taken apart when it goes, and the storage given back. What it
does and in what order is libc++'s, so a class that prints as it is copied
prints the same lines: `push_back` that has to grow builds the new element
first and then moves the old ones, `insert` with room builds a new last
element and assigns the rest up, and capacity goes 1, 2, 4. `vector<int>
r(3, 7)` is three sevens; it was read as a range from 3 to 7, because the
range constructor is a template the standard constrains to iterators, and it
is constrained here too.

**An object is copied by its class's own code wherever C++ copies one.** A
class with a copy constructor or an assignment of its own, a class with a
table pointer, and a class holding or deriving from either - every struct
holding a vector, for one - is told to the C stage with `#pragma py2bin owning
NAME COPY ASSIGN`, and from there every copy C makes of that struct is a call:
an assignment calls ASSIGN, and an initialiser, a parameter taken by value and
an answer handed back call COPY. However a pass came to write the copy, it is
made by the class's code. Where the class wrote neither, the translator writes
the ones C++ writes, member by member, as C from the class's layout. Before,
such a copy was its bytes: two objects owning one buffer, and - with a table
pointer - a `Base` copied from a `Derived` through a reference that answered
virtual calls as the `Derived`. clang++ prints `derived base base` for that
program; py2bin printed `derived derived derived`.

And a new object is built as a copy, not assigned over nothing: an answer is
copied into the caller's room with `__py2bin_copy_into`, which the C stage
makes with the copy constructor, where it was `*__ret = value` - a class's
`operator=` handed storage that held no object. The same for a thrown object,
a member built from what it was given, and a parameter taken by value. A
derived class with no copy constructor was copied with its base's, which
copied the base and left the rest as whatever was there.

**A string literal is printed as it was written.** Nearly every pass that
turns C++ into C read a string as readily as code. `printf("Point(%d)\n",
p.x)` in a program with a class `Point` had `Point(%d)` taken for a temporary
to build; `"Point(1) and Point()"` printed `__py2bin_temp_2 and
__py2bin_temp_3`; `"p.twice()"` printed `Point__twice(&p)`; `"class A { };"`
printed nothing at all; and a constructor printing its own class's name built
another of itself every time it ran. Help text, a fragment of JSON, a script
handed to a browser: anything that looked like C++ came out as something else,
and nothing said so. Every string's body is now put aside right after the dead
`#if` arms are emptied - before the first pass that reads code - and put back
when the C is written, so no pass can read it. A character literal that is a
bracket or a quote is written as its escape.

**`free` gives storage back.** The allocator was a fixed arena whose `free`
kept nothing, which did not matter while nothing let go of storage. Each block
now carries a header with its size class, and a block given back goes on its
class's list and is handed out again, cleared, as fresh arena storage always
was. A pointer that is not a block's start - a second free, the stack, the
middle of a block - is left alone rather than put on a list. Under four threads
the lists are behind a ticket lock, waited for by reading: waiting with the
atomic add wrote the word on every turn, and on ARM64 each write broke the
reservation of the thread handing the lock on - four threads took six seconds
over eight thousand allocations.

Smaller, found on the way: a member initialised from a reference parameter was
handed the address of the pointer; `&r.items[i]` through a reference lost its
`&`; `items = fresh` with `items` a pointer to a class with an `operator=` was
an assignment of the object; a range-for over `const char *names[]` asked the
array for its `size()`, and a trailing comma counted as one more element.

Still to come, and said here so nobody is surprised: map, set, list, deque
and the unordered containers still share storage when copied - that is the
next round. A temporary lives to the end of its scope rather than the end of
its statement, and catching by value, capturing by value, a pair and an
aggregate's braces build a member and then assign it where C++ copies it: the
values are right, and a class that prints as it is copied prints differently.
The string, which was the other half of this paragraph, is the note above.

### 0.9.13 - an include guard written twice

`examples/webview2` stopped building - `expected a type name, found
'HRESULT'` - and so did any program with a header shaped like `#ifndef CLOCK_H`
/ `#define CLOCK_H` / `#include <time.h>` / `typedef unsigned long count_t;` /
a class with a method answering `time_t` / `#endif`. clang++ prints `42 7` for
that program; py2bin said `time_t` was not a type.

Every directive is lifted above the classes before they are written out,
because a method that calls printf needs <stdio.h> read before it. A
conditional is lifted whole only when it holds nothing but directives - one
guarding code stays where it is, so what it guards stays guarded - and a
typedef is code. So the guard stayed below the classes and kept its `#include`
down there with it, and the class was written above the header declaring what
it names. The example's header is that shape: py2bin's `<unknwn.h>`, which is
where HRESULT comes from, and typedefs of the program's own, in one guard.

An include guard is not a condition in that sense - a header is pasted once,
so its guard holds on the one copy there is - and one holding code is written
twice now: around the directives leading its code, above the classes and
without its `#define`, and around everything from its first line of code on,
where it was and with it. A name defined before the header still skips both
copies, and one that was not is defined where it always was. A guard inside a
guard, which is what pasting a header that includes another makes, is split
the same way. What is not plainly an include guard stays whole, as before: a
second arm, a first line defining something else, the guard's own name read
again inside it, or a pragma, which is about the lines around it.

Only the leading directives move, because the first version of this moved them
all and a rebuild of SidecarBridge said so. OpenSSL's <kdf.h> declares its
functions, then defines names as numbers, and continues three of those
`#define`s onto a second line; the lifted line took its backslash up to the
top of the unit and left the name it continued with below, as a line of code,
and the build stopped on a `0` where a type belonged. A directive and the lines
its backslash carries it onto now move as one, at the top of a file as well as
inside a guard, and a directive written after code stays after it.

And the example. `tools/webview2_interfaces.py` declares every slot
`STDMETHODCALLTYPE`, as the vendor's header does, so `put_Bounds(RECT bounds)`
is called the way Windows takes a struct and not with the address of the
caller's own. On a Windows target the header now includes `<windows.h>` for
`HWND` and `RECT` instead of declaring them - its `RECT` was another struct
than the SDK's - and on any other target, where `<windows.h>` is refused, it
declares those two and nothing else, `BOOL` and `LPCWSTR` coming with
`<unknwn.h>`. `webview2_min.h` was regenerated from a fetched `WebView2.h`: the
same 86 slots in the same order, each with the word added. The example builds
for all six targets and prints `1 1 2` here, and the translated call is
`((HRESULT (__stdcall *)(struct ICoreWebView2Controller *, RECT))(...))(controller,
bounds)`.

The project added to the sweep is a guarded header including another guarded
one, each holding an include and a typedef, with a macro continued onto a
second line after the class, and it agrees with clang++.

2246 tests, 638 programs against clang++, 12 projects, 3882 builds across six
targets.

### 0.9.13 - a token handed back by value

SidecarBridge's `windows` branch builds to `main.exe` now, and reading what it
built turned up this: `host->webView_->remove_WebMessageReceived(
host->webMessageToken_)` - an `EventRegistrationToken`, eight bytes, handed by
value to a method WebView2 implements. The call through the table was written
the way this translator hands an object to a method of its own, as its
address, and WebView2 would have read the address as the token. It built, and
nothing said a word.

A method a Windows DLL implements reads a struct small enough to fit a
register as its bytes - on x64 one of 1, 2, 4 or 8 bytes, on ARM64 anything up
to 16, in one register or two - and anything bigger as the address of a copy
it owns and may write to. py2bin's own calls pass every aggregate as its
address and let the callee copy, which is right between two functions py2bin
compiled and wrong for one somebody else did. What tells the two apart is the
word the header declares the method with: `STDMETHODCALLTYPE`, which py2bin's
`<rpcndr.h>` now spells `__stdcall`, as the SDK does. The C stage keeps the
word on a function pointer's type and on a function declared with it, and on
Windows a call through such a pointer hands a struct over by the platform's
rule. The translator writes a call through a slot declared that way - or
through an override of one, declared or not - with the struct by value and the
word in the cast, and leaves the size to the C stage, which is where it is
known. `put_Bounds(bounds)`, sixteen bytes, now goes as the address of a copy.

What is not written that way is refused by name: a `double` through such a
pointer, which Windows passes in a floating-point register; a struct of
floating members on ARM64; two words with one argument register left on ARM64;
a function declared `__stdcall` that Windows would hand something it does not
read; a function made into a pointer of the other kind where the two calls
differ; and an override Windows may call that takes an object by value,
refused by the translator because the size that decides is read after it. Off
Windows the word means nothing, as it means nothing to clang there, and the
call is py2bin's own.

The corpus program hands a 24-byte struct through a `__stdcall` pointer to a
`__stdcall` function that writes to its copy, and prints what the caller still
holds.

2238 tests, 638 programs against clang++, 11 projects, 3882 builds across six
targets.

### 0.9.13 - a member built from a value

`WindowsTransport::WindowsTransport(EventHandler eventHandler) :
eventHandler_(std::move(eventHandler)), pairingCode_(), macID_(computerID())`
- a member built from what a free function answers by value. The constructor's
body is rewritten with the initialiser list still in it, one marker per entry,
so the temporary that call needs was written in front of its entry, which is
right. The entries were then taken out and the subobjects built at the top of
the body, in the order C++ builds them - and the temporaries were left where
they were, below: `this->macID_ = *&__py2bin_value_1;` came before
`__py2bin_value_1` was declared.

What is written in front of each entry now goes with that entry, and is put
back in front of the subobject it builds - the base included. Each one, and not
all of them at the top: a member whose value reads a member built before it
still reads it after that member exists, which is what C++ promises and what a
single block at the top would have broken without a word.

2221 tests, 637 programs against clang++, 11 projects, 3876 builds across six
targets.

### 0.9.13 - a static member called by its own class

`payload << "\"state\":\"" << escapeJson(state)` inside
`BridgeSession::sendInitialState`, where `escapeJson` is a `static` member. A
bare call to one of a class's own members means `this->` - except a static
one, which is never given the object. The pass that hands a member call its
receiver back, so that an answer used as an object (reached on, or written to
a stream) is written through space the caller provides, named the static one
too: it reached the C as `BridgeSession__escapeJson(this, &answer, &state)`,
one argument more than the function takes. A static member is skipped there
now, and the pass after it writes it as the function it is.

And `for (char c : text)`, which declares `c` with a `:`. The reader that types
a name knew `=`, `;`, `,`, `)`, `[`, `(` and `{` after a declarator and not
that, so the type it found for a loop's variable was the nearest other `c` -
in a program that also had a `const char *c`, `result += c` was chosen by that.
A `:` that is half of `::` is still nothing: `int Box::size` does not declare
`Box`.

2220 tests, 635 programs against clang++, 11 projects, 3864 builds across six
targets.

### 0.9.13 - a second conditional argument

`if (!sendControlMessage(text.empty() ? "clipboardError" : "clipboardText",
text.empty() ? "Windows clipboard is empty or unavailable." : text))` - two
conditional arguments to a call taking `const std::string &`, the second with a
literal in one arm and a string in the other. C++ gives that conditional one
type, the string, and converts the literal in its own arm; py2bin writes it as
the `if` C++ means, in front of the statement. It did that already for one such
argument, and not here.

The check for where the `if` may go read every colon as a label, so the first
argument's conditional stopped the second from being written out; and every
keyword as a braceless body, so a call in an `if`'s own condition was never
lifted either. It reads what actually encloses the call now. A label is looked
for only where a label can be, at the front of the statement. An `&&`, `||` or
`?:` refuses only when it stands outside the call's own parentheses, where the
call is evaluated only sometimes and a lifted condition would be evaluated
always - the same operators inside an earlier argument are that argument's
business, since C++ does not say which argument goes first. And a keyword is
allowed only as an `if` or a `switch` at the front whose parenthesis is still
open at the call, which is a condition evaluated once; a loop, an `else`, a
`case` and a braceless body keep the refusal, and each of those is a test.

Reading what encloses the call also closed a hole the old check had left open,
the other way. It looked only for a keyword or a colon, so a call that was the
right operand of `&&` - `ok && send(none.empty() ? fallback() : none)` - had its
conditional lifted in front of the statement, and `fallback()` ran whether or
not `ok` was false. clang++ prints `0 0` for that program; py2bin printed `0 1`,
without a word. Refused now, and loudly: the conditional stays where it is and
the C stage will not carry a struct through `?:`.

The corpus program's untaken arm calls a function that counts, and the count is
printed, so an arm evaluated that should not have been is a wrong number.

2217 tests, 633 programs against clang++, 11 projects, 3852 builds across six
targets.

### 0.9.13 - a value a captured holder answers

`const Bytes frame = session->encrypted(packet);` inside
`auto sendControlMessage = [&](const std::string &kind) { ... }`: a method
answering an object by value, reached through a smart pointer the lambda
captured by reference. A capture by reference was a pointer member, and every
use of it was dereferenced before any other pass looked at the body -
`(*this->session)->encrypted(packet)`. The pass that gives a by-value return
the space it writes into finds its receiver by name, and that is not a name,
so the call reached the C stage as a member call on a struct.

This is the second of the two causes behind most of what went wrong in a
program of this size: a pass keys on a name, and a capture was not spelled as
one. The same capture written as a reference member of an ordinary class -
`std::shared_ptr<Session> &session;` - had always worked. So that is what a
capture by reference is now: a reference member, with the body keeping the
name and the dereference written when the method is. Every pass that already
handled a reference member handles a capture the same way.

It exposed an older gap in exactly that path: an assignment through a
reference member in a method was left out of the dereference, so `count =
count + 1;` stored an int into the pointer the reference is held as. A
reference is never re-seated in C++, and the constructor, which is where one is
bound, is written apart - so every other use goes through it now.

2208 tests, 632 programs against clang++, 11 projects, 3846 builds across six
targets.

### 0.9.13 - the library calls a forwarded pointer makes

A program forwarding a mouse and keyboard clamps a coordinate into 0..1,
rounds it onto a 65535 grid, compares a scroll delta against a threshold,
lowers a key's name, and paces a capture loop. Three of those were wrong, in
three different ways.

`std::clamp` and `std::transform` did not exist - a build that stopped. They
are in the shipped `<algorithm>` now, written the way its `min`, `max` and
`sort` are.

`std::round` was refused by name on x86-64, whose one rounding instruction
cannot break a tie away from zero - also a build that stopped. It is worked out
exactly there now, from `trunc`: the fraction `x - trunc(x)` is exact, and one
step away from zero is added when it is at least a half. Not the usual
`floor(x + 0.5)`, which answers 1 for the largest double below one half; and
negative zero, NaN and the infinities come back as `round()` says. The same
lowering is reachable by name, so a test runs it on arm64 against arm64's own
instruction and compares them bit for bit.

And `std::abs` on a double built and answered wrongly. By the time a call is
compiled the `std::` is gone, and C has one `abs`, taking an int - so the
double was truncated on the way in, and `std::abs(-0.5) > 0.01` was false. A
scroll of less than a whole unit was ignored with no diagnostic. In C the
translator wrote, py2bin's own `abs` now answers for the type it is given: a
double or float as its magnitude, a 64-bit integer at its full width. C keeps
C's answer, and a program's own `abs` is its own.

2207 630 11 3834 tests,  programs against clang++,  projects,  builds across six
targets.

### 0.9.13 - a stream seeked with the SDK's integers

`memoryStream->Seek(zero, STREAM_SEEK_SET, nullptr)`, then
`stat.cbSize.QuadPart`. py2bin's `<objidl.h>` writes the eight-byte integers
the SDK passes by value as the integers they are - a struct passed by value
through a foreign table is the one thing py2bin cannot spell, and on Windows an
eight-byte struct travels where an eight-byte integer does. A program written
against the SDK hands the struct: `LARGE_INTEGER zero{}`. So `Seek` reached the
C stage with a struct where a `long long` was wanted, and was refused.

It is passed as its one member now, and a pointer to one as a pointer to its
member - in C the translator wrote, where nothing else could have been meant.
Except where the struct's class has a conversion operator: the translator does
not yet apply one to an argument, and a member read where the program's
`operator long long()` was meant would print the wrong number without a word.
That case is still refused, and a probe for it prints clang++'s answer or
nothing.

And `STATSTG`'s `cbSize`, which the header declared as the integer too. A
member has no reason to be written that way - the bytes of a `ULARGE_INTEGER`
are the bytes of the integer - and `stat.cbSize.QuadPart` read a member out of
something with none. It is the SDK's type now.

The corpus program implements IStream itself, so every value a call hands over
is kept and printed: a value that arrived wrong, or a slot that dispatched to
the wrong method, is a wrong number.

2202 tests, 629 programs against clang++, 11 projects, 3828 builds across six
targets.

### 0.9.13 - a base pointer handed through a table

`encoder->Initialize(stream, WICBitmapEncoderNoCache)` - an `IWICStream *`
handed to a parameter that is an `IStream *`. C++ converts a pointer to a class
into a pointer to any of its bases wherever one is wanted, and C makes you
write the cast. This translator writes it for a return, a free function and a
method called by name; it finds each of those by the name of what is called.
A virtual call has no name - it is a call through the object's table, with a
cast in front of it saying what each parameter is - so the derived pointer
reached the C stage as it was and was refused, on a line that is correct C++.
The cast in front of the call is where the parameter's type is read now.

Only for a base at offset zero: the first base, and its first base, however
far up - three levels, for COM's streams. A second base is a member further
along, and a cast to it would say the right type and point at the wrong bytes.
That one is left for the C stage to refuse, so it is a build that stops and not
a program that runs and is wrong; the probe for it prints clang++'s answer or
nothing.

2196 tests, 629 programs against clang++, 11 projects, 3822 builds across six
targets.

### 0.9.13 - a reference a header spells as a pointer

`CoCreateInstance(CLSID_WICImagingFactory2, nullptr, CLSCTX_INPROC_SERVER,
IID_PPV_ARGS(&factory))` and `factory->CreateEncoder(GUID_ContainerFormatJpeg,
nullptr, &encoder)` - a GUID handed to a parameter C++ declares as a
reference. The Windows headers are written for both languages and say it once
for each: `REFGUID` is `const GUID &` to C++ and `const GUID *` to C. py2bin
reads the C branch, so both calls reached the C stage as a GUID where a pointer
was wanted and were refused, on lines that are correct Windows C++.

The translator could not fix it, because it never sees the declaration: a
header py2bin ships is read by the C stage, after translation. So the C stage
does it, in the one case where it cannot mean anything else - C the translator
wrote, and an object of exactly the type the parameter points at. In C++ a
pointer parameter is never handed an object, so the declaration that argument
met was a reference, and its address is what is passed. C somebody wrote keeps
the diagnostic, because there it is an error.

It had to be done three times over, because a call reaches the C stage three
ways: a named function, a call through a pointer - which is also how a method
is reached through an interface's table - and an import from the vetted table.
The last one needed its prototype's parameter types, which the parser read and
threw away once it had the result type; they are kept now. Whether an argument
is that object has to be settled before the argument is evaluated, since
evaluating it twice would repeat whatever it calls - which is the same question
`sizeof` asks, and the two share the answer.

Still refused, and loudly: a method that *implements* such a parameter and
reads the GUID as `format.Data1`; and `IID_IUnknown`, which py2bin's headers do
not declare.

2196 tests, 629 programs against clang++, 11 projects, 3822 builds across six
targets.

### 0.9.13 - a file-scope object given its members

`static Plain kept = {11, 2};` outside every function, and the program read
two zeroes where it had spelled two numbers. No diagnostic and no build
failure - the worst kind of wrong.

A file-scope object's constructor has nowhere to run in C, so this translator
takes the value off the declaration and writes the call at the top of `main`
instead. A plain struct has no constructor: it is an aggregate, and writing
the members out is what builds it, which is C already. The value was taken off
anyway and handed to a call that was never written. It is only taken off now
where there is a constructor to take it to.

And `IID_PPV_ARGS(&factory)` - one name standing for two arguments, and which
two depends on the type of what it is handed. The Windows SDK writes it
`__uuidof(**(pp)), IID_PPV_ARGS_Helper(pp)`, which asks the compiler what `pp`
points at; a macro cannot answer that, and py2bin's `__uuidof` takes the name
of an interface rather than an expression. So `CoCreateInstance(..., CLSCTX,
IID_PPV_ARGS(&factory))` reached the C stage with four arguments where the API
wants five. It is read from the declaration of `factory` now and written as the
pair the same header's C branch uses - and refused by name where the type
cannot be read, because an interface id spelled wrong is a call that asks an
object for something it is not.

2190 tests, 628 programs against clang++, 11 projects, 3810 builds across six
targets.

### 0.9.13 - the names a desktop is driven by

py2bin ships its own `<windows.h>`, because the SDK's headers demand GCC or
MSVC, and that header carried the calls and almost none of the names they are
called with. So a companion that shares a desktop - which is what these calls
are for - named one constant after another that nothing declared, each one
stopping the build on a line that is correct Windows C.

`GetSystemMetrics(SM_XVIRTUALSCREEN)`: the header had the primary display's
width and height and nothing else, so a program asking where the desktop
*begins*, which a machine with a second monitor to the left of the first has
to ask, had no name for it. `BitBlt(..., SRCCOPY | CAPTUREBLT)`: no raster
operations at all, and CAPTUREBLT is the one that catches the windows drawn
with layered transparency - without it a screen share comes back with holes in
it. `SetClipboardData(CF_UNICODETEXT, ...)`, `GlobalAlloc(GMEM_MOVEABLE, ...)`,
`CryptProtectData(..., CRYPTPROTECT_UI_FORBIDDEN, ...)`, `Stat(&s,
STATFLAG_NONAME)`, and the eighty-one virtual keys a forwarded keyboard is
spelled with, VK_PRIOR and VK_NEXT among them, which are Page Up and Page Down.

The corpus program that covers them is built for Windows with the values
written out beside the names and compared at compile time, because a negative
array size is not a program: the sweep does not run a Windows binary, so that
is the only place the numbers themselves are asked about rather than the
spelling.

2190 tests, 626 programs against clang++, 11 projects, 3798 builds across six
targets.

### 0.9.13 - a temporary a block names again

This translator writes objects of its own - the temporary that holds what a
call answered, the one that holds an operand - and numbers them. Every counter
started at one again inside a block, so the name a block gave an object could
be the name the function around it had already given a different one. In C that
is an inner declaration shadowing an outer, which is legal and harmless on its
own; what made it wrong is that the enclosing scope's destructors are written
*inside* the block, at each `return` and `break` and `continue`, and there the
name means the block's object. A `vector<uint8_t>` the function built was taken
apart by a destructor holding a `string` the loop had made.

The numbers a scope used are read once, where they are written, and handed to
every block inside it - so a block three deep avoids the names of all three
scopes above it, and a sibling block is free to reuse what it never sees.

2190 tests, 625 programs against clang++, 11 projects, 3792 builds across six
targets.

### 0.9.13 - a declaration behind a lifted block

`const std::string message(plain.begin() + 1, plain.end());` written after an
`if (...) { ... }`. A block is lifted out of the body it sits in and stands as
a mark between two NULs while the body around it is rewritten - and the reader
that types a name, asking where the statement began, read that mark as an
ordinary word. A word that does not lead a type means "no declaration starts
here", so this one was invisible: `message` was then typed by whatever some
*other* function in the unit declared under that name, which was a `char *`.
The address a `const std::string &` parameter wants was not taken.

No program's text holds a NUL, so the mark can only ever be one of these. Two
unit tests, one with the block lifted and one with it written out, which is
what says the fix is about the mark and nothing else.

And `strtod`, which their `jsonNumber` reads a number with. py2bin's
`<stdlib.h>` ships as C source for the same reason its allocator does - it
links nothing it did not compile, and a C runtime's `strtod` lives in a
library it has no linker for. `atof` comes with it. What the corpus program
checks is not only the value but where the reading stopped, which is how a
caller tells "no number here" from "the number zero".

And the literal-blanking trap again, in the two readers that say where an
object was declared. A program that writes `jsonString(message, "proof")`
spells the name of a later local inside a string; read off the raw text, that
counted as the declaration of `proof`, so an early `return` above it took
apart an object that did not exist yet - reported by the C stage as a name
declared nowhere, on a line that is correct C++. The blanked copy is the same
length, so the offsets still point at the real text.

And the same split again, for a declaration whose two arms do not agree with
each other: `const std::string stableID = deviceID.empty() ? deviceKind + ":"
+ deviceName : deviceID;`. The declared type is what the object is - the
program spelled it - so one arm reading as that class is enough; an arm the
reader cannot work out is left to the assignment, which is the pass that knows
how to convert one.

`sendFrame(socket, session->encrypted(packet), session->sendMutex)` - a method
that answers an object by value, reached through a smart pointer. A value
return writes into space the caller provides, so the call needs a temporary:
the pass that makes one looked the method up on the holder, which does not
have it, and the pass that fills the temporary ran after the arrow had already
become a call on what it answers. Both follow the arrow now, and the filling
runs before the operators as well as after.

And `std::array<std::uint8_t, 16> tag{};` - a declaration written with braces,
which the reader that types a name did not count as one. It knew the four other
ways to write a declaration and not that one, so the only `tag` it could find
in the unit was a `const std::string &tag` parameter of another function; the
range `insert` written for `tag.begin()` was then the one taking characters,
and the C stage reported the mismatch on a line that is correct C++. This is
the same failure as every other in this note - a name typed from a declaration
somewhere else in the program - and it stops being rare the moment a project
has four files with ordinary names in them.

2188 tests, 624 programs against clang++, 11 projects, 3786 builds across
six targets.

### 0.9.13 - a declaration whose value is a conditional

`path directory = length > 0 ? path(buffer) : temp_directory_path();` - the
third place a conditional stands whole, after a `return` and a call argument.
Left to the passes below, they hoist what an arm calls into a temporary ahead
of the statement, and then *both* arms are evaluated: their program asked the
filesystem for a temporary directory whether or not it needed one. It is split
into the `if` C++ means, before anything hoists.

The empty statement the split writes after the `else` is load-bearing. The
pass that hoists what a call answers puts its temporary at the start of the
statement that uses it and finds that start by scanning back over whole
`{...}` groups; with no `;` to stop at, the temporary for the statement *after*
the split landed in front of it, reading an object that had not been given a
value yet.

And what the split then exposed: `path directory(buffer);` inside the `if`,
where `buffer` is declared by the function around it. A block is rewritten on
its own, so the block's text does not hold that declaration - and the reader
fell back to the *first* one anywhere, which in a program of four files is
some other function's `char buffer[]`. It chose the `char *` constructor for a
`wchar_t *`. The overload choice carries the scopes around the block now, the
way the rest of them do.

`sendFrame(session->socket, frame, session->sendMutex)`, where the parameter
is a `std::mutex&` and `session` is a smart pointer. The address of a
reference argument is taken only where the argument's type can be read, and
reading a member through a holder means asking the holder what its
`operator->` answers - a method, and by the time a body is rewritten the
holder's own body has been emitted elsewhere and is not in the text to ask.
What each class's arrow answers is remembered while the bodies are still
there, beside the members that were already kept for the same reason. An
address may also be taken through that arrow now: `op_arrow(&session)->m` is a
member of what the call points at, while a call followed by a `.` is a member
of a temporary and still has no address worth taking.

2184 tests, 620 programs against clang++, 11 projects, 3762 builds across
six targets.

### 0.9.13 - what a lambda answers

`const Bytes nonce = [&] { Bytes value; randomBytes(value, 32); return value;
}();` - what a lambda answers is read from its `return`, and the reader was
asked of the lambda's body and the whole file joined. It takes the last
declaration of that name anywhere, and `value` is a name a program uses in a
dozen functions: this one was given the type of a `const wchar_t *value`
written somewhere else entirely. The body is asked first now, the file after
it - the seventh pass this week to need the same thing.

2184 tests, 617 programs against clang++, 11 projects, 3744 builds across
six targets.

### 0.9.13 - a walk that never came back

`--library libcrypto-3-x64.dll` on their build ran for three hours with no
output and was then killed by the kernel. Naming a library makes the C stage
walk every call the unit makes, and that walk went from the function bodies
into the types hung off their declarations - which is a graph, and a cyclic
one wherever a struct reaches itself through a pointer. `PROPVARIANT` does,
through a typedef declared before its body, and so does every COM interface.
A walk with no memory of what it had seen never came back: the work list grew
by a million entries a second. It keeps the same set of visited objects the
walker beside it always kept, and finishes on their unit in five seconds. Only
reachable with `--library`, and only where some undefined prototype takes an
aggregate by value, which is why no corpus program had ever entered it; it is
a unit test now, with a timeout.

Then `value.back()` and `value.pop_back()` - how a program trims a string from
the end - which the shipped `<string>` had neither of.

2184 tests, 616 programs against clang++, 11 projects, 3738 builds across
six targets.

### 0.9.13 - the desktop calls a companion makes

`held.swap(activePointerModifiers);` under a lock, so the work is done outside
it. The shipped `<vector>` had no `swap`, and there is nothing else in it that
says "and leave the other one empty".

And twenty-four Windows entry points a program that acts on the desktop for
somebody else calls: it presses keys and moves the pointer (`SendInput`,
`SetCursorPos`), reads and writes the clipboard, copies the screen into a
bitmap through GDI, hands the memory back with `GlobalFree` and `LocalFree`,
and keeps a secret with DPAPI's `CryptProtectData`. All of them ship with
Windows and are bound by the loader, so they belong in the import table rather
than behind `--library`, which is for a component somebody else shipped.

And a call on a member reached the same way: `session->socketClosed.exchange(
true)` inside the closure, where the receiver is again not a name.

`if (session_ == session) { session_.reset(); }` - two holders compared
against each other, and one let go of without anything to put in its place.
The shipped `shared_ptr` and `unique_ptr` compared only against a raw pointer,
so the comparison was handed a holder where a `T *` goes, and neither had a
`reset` that takes nothing. With both forms present, `a == nullptr` was
ambiguous between them: C++ turns a null constant into a pointer by a standard
conversion and into a holder only by that holder's own constructor, and the
standard one wins - which the overload chooser now says.

And the operand of that comparison, when the closure is what holds it: the
capture is a pointer, so `session` arrives as `(*this->session)` - not a name,
so the rule that hands an object over by address did not fire and the operator
was given one by value. `&(*p)` is `p`.

`std::vector<uint8_t> result(n);` - n elements, each value-initialised, which
is what a program writes when it is about to fill a buffer. The shipped
`<vector>` could be built empty or from a range and not from a count, and
`reserve` takes storage without building anything - so the elements would have
been whatever was last left where they sit.

2184 tests, 615 programs against clang++, 11 projects, 3732 builds across
six targets.

### 0.9.13 - an assignment through a capture

`session->closed = true;` inside a lambda that captured `session`. The capture
is a pointer to the holder, so the left of the assignment arrives as
`(*this->session)->closed` - not a name, and the pass that turns an assignment
into the class's own `operator=` walks the names this scope knows. The
`std::atomic<bool>` member was handed an `int`, and the C stage said so. The
member's class is read by following the arrow, before the arrow becomes a call.

2184 tests, 610 programs against clang++, 11 projects, 3702 builds across
six targets.

### 0.9.13 - the nearest declaration, twice more

`auto session = std::make_shared<Session>();` in one function and
`BridgeSession session(7);` in another written above it. `auto` is not a type,
so the reader that finds declarations passes over it - and passed over, the
declaration further away won: a lambda capturing the first was given the type
of the second, so the closure held a `BridgeSession *` and was handed the
address of a holder. An `auto` nearer than the typed one is now the one
answered, through the promise its initialiser makes.

And `makeResponse(localAddress_, instance, host)` written inside a nested
block, where `instance` and `host` are declared by the function around it and
named again in another file's entry point. A block is rewritten on its own, so
what the function around it declares is in neither the block's text nor the
file's - and the reader answered with `HINSTANCE` and `WebViewHost`, so the
address a reference parameter wants was not taken. The pass carries the scopes
around the block now, the way the rest of them do.

2184 tests, 609 programs against clang++, 11 projects, 3696 builds across
six targets.

### 0.9.13 - an arrow written on a dereference

`session->closed` inside a lambda that captured `session`. Inside the closure
the use is written through the capture, so the arrow stands on
`(*this->session)` and not on a name at all - and the pass that turns an arrow
into the holder's own `operator->` keys on names. The class is read off the
expression instead, and only where that class writes one: `(*p)->m` on a
pointer to a plain struct is C already.

And `describe(value)`, where the parameter is a `const std::string &`: the
reader was asked what `value` is without being told where the call is, so an
`int value` in a function further down answered for the string here and the
address the parameter wants was not taken. The same shape as the last two
rounds - a name two functions apart both use, and a reader that takes the last
declaration anywhere when it is given no position.

Still refused, by name: a smart pointer passed *by reference* and reached
through, which is the same arrow on a name py2bin carries as a pointer.

2184 tests, 608 programs against clang++, 11 projects, 3690 builds across
six targets.

### 0.9.13 - an array of objects, and a holder asked

`const std::string values[] = {"sbp=3", "build=windows", made + more};` - an
array of objects whose elements are not objects. C++ builds each from what is
written for it; copied instead, the C read `values[0] = *&"sbp=3";`, and the
address of a literal is not something to take. Built now where the element's
value is a literal or a name, which are the two things the reader settles
without guessing - asked about `made + more` it answers with the type of one
half, and an element built from that half would be the wrong string with
nothing said.

`if (held)` and `static_cast<bool>(held)` on a smart pointer. C++ gives every
one of these an `operator bool`; py2bin's had only the `!` of it, so a
condition on a holder was refused - and a cast of one to bool was refused too,
which is the same question written the other way. The pass that asks an object
in a condition reads the cast now as well.

2184 tests, 607 programs against clang++, 11 projects, 3684 builds across
six targets.

### 0.9.13 - a receiver named like another

`output.insert(output.end(), name.begin() + start, name.begin() + length)`.
A member template's copies are made from the calls, and which class a call is
on is read from the receiver - asked of the whole file rather than at the
call, so the reader took the last declaration of that name anywhere. `output`
is a name two functions apart may both use: a `Bytes &output` here and an
`ostringstream output` a few hundred lines down, and the second answered for
the first. The call was taken for one on another class, no copy was written
for it, and the C stage was handed a call to the one-value `insert` with a
range's arguments.

2184 tests, 605 programs against clang++, 11 projects, 3672 builds across
six targets.

### 0.9.13 - a struct with more than one name

`typedef struct _CRYPTOAPI_BLOB { ... } CRYPT_INTEGER_BLOB, ..., DATA_BLOB,
...;`, and then `output.pbData`. A plain struct's body is hoisted out of the
text before a function body is rewritten, so the table of what each class
holds is all that is left to ask - and it was keyed by the tag, which is the
one name a program never writes. It carries every name the declarator list
gives, the ones a later typedef names off those, and the ones written without
the body in front of them.

`frame.insert(frame.end(), payload.begin(), payload.end())` - a range put into
a vector at a position, which is how a program joins two of them. The shipped
`<vector>` had `insert` for one value and not for a range.

2184 tests, 604 programs against clang++, 11 projects, 3666 builds across
six targets.

### 0.9.13 - a conditional, and a name of the program's own

Seven more of theirs.

`f(ok ? "127.0.0.1" : address)`. C++ gives `?:` one type, so the literal arm
becomes a string and the whole conditional answers one; py2bin lowers a
conditional through a single machine word and was handed a `char *` and a
struct. It is written out as the `if` C++ means - but only where the
conditional is exactly one argument of a call, which is the one place its
extent can be read off the text, and only in front of a statement that may
have another put before it. `while (f(c ? a : b))` asks the condition once a
turn, and lifting it would ask it once.

`Bridge *__py2bin_on = __py2bin_a->on;` - the declaration py2bin writes into
a thread's trampoline. The rewrite that turns an assignment into a class's own
`operator=` had just been widened to read a whole expression, and read this
declaration as an assignment through a pointer: the type stayed standing in
front of the call that replaced it. A statement's own `=` has punctuation in
front of it, or a word that is not a type.

`using Bytes = std::vector<uint8_t>;` and then `Bytes(first, last)`. The alias
is a typedef by the time the template copies exist, and the reader that types
an expression looks a class body up by name - so `hello.begin()` on a `Bytes`
had no type at all, the range constructor's copy was never made, and the build
site was refused for taking two arguments where the class had a constructor
taking none.

And once the copies were made, two of them: one for `uint8_t *` and one for
`const uint8_t *`, which are two types in C++ and one in C. They came out as
the same function defined twice. A template constructor gets one copy per
signature the C has, not per spelling the program wrote.

`typedef struct _CRYPTOAPI_BLOB { ... } CRYPT_INTEGER_BLOB, ..., DATA_BLOB,
...;` - one body and eleven names, which is how <wincrypt.h> writes it and how
most C writes anything. The reader looks a class body up by the name in front
of its brace, so `output.pbData` on a `DATA_BLOB` had no type; it reads the
declarator list now, every name in it.

And then the same name in two functions. `DATA_BLOB output;` in one and
`std::ostringstream output;` in another two thousand lines down: the reader
takes the last declaration anywhere when it is given no position to be
nearest to, so the second answered for the first. The constructor choice is
made with the position of the body it is in.

`<sstream>` on its own. Every class in it holds a `string`, and the header
that declares one was not part of it - so a program that included <sstream>
and not <string> had `struct ostringstream { string held; }` emitted above the
type of its own member.

2184 tests, 603 programs against clang++, 11 projects, 3660 builds across
six targets.

### 0.9.13 - the scopes a block sits inside

Six of theirs, all found by building their Windows companion.

`char text[INET_ADDRSTRLEN]{}` declared in a loop body, used inside an `if`
inside it. The C++ stage lifts every nested block out and rewrites it on its
own, so a name the enclosing function declared is not in the block's text at
all - and the reader, falling straight through to the whole unit, found
`string text;` inside py2bin's own `<filesystem>` again. A block now carries
the text of the scopes it sits inside, nearest first, and a name is looked up
in one scope at a time the way C++ looks it up. Handing the reader all of them
joined does not do it: it answers with the last match, which is the header's.

`freeaddrinfo(addresses);` - a call to a symbol py2bin imports, written as a
statement, where the header's prototype says it answers nothing. Read through
the value path, it was refused for having no value to give, which is what the
statement had not asked for.

`SOCKET listener = socket(...)`. Windows spells a socket `UINT_PTR`: an
unsigned integer wide enough to hold a pointer, which nothing ever follows.
The vetted table called it a pointer, so a program declaring it the way
Windows declares it was refused for agreeing with Windows. There is a kind for
that now - a handle: a pointer, or a word of the same width. A plain `int` is
still refused, and `ptr` is untouched, so a `PyObject *` still cannot be an
integer somebody made up.

`sockaddr_in address{}` was built one member at a time - which is a pass for
members whose class has a constructor to call. `char sin_zero[8]` was handed
`= 0`, which is not C, and `sin_addr`, being a struct, was left out and
arrived holding whatever the stack held. Where no member's class writes a
constructor, the struct is an aggregate in C exactly as it is in C++, and C
initialises it.

`discoverySocket_ = static_cast<uintptr_t>(socket);` where the member is a
`std::atomic`. The rewrite that turns an assignment into the class's own
`operator=` read a name and a number, and a cast is neither by the time it
gets there - so the statement stood and the C stage was handed a struct being
assigned an integer. It reads the whole expression now, to the `;`, and hands
back anything it cannot type unchanged.

`struct Session { int socket = 0; };`. A struct with no method in it is C
already and goes out exactly as it was written - which put the `= 0` in front
of a C compiler. A value on a member is C++ wherever it is written, and it
belongs in the constructor; a struct with one goes through the machinery that
writes it there. An `=` inside an `enum` written in the body is still C, and
is left alone.

2184 tests, 598 programs against clang++, 11 projects, 3630 builds across
six targets.

### 0.9.13 - a local that shares a name with a header

`char text[64]; ... localAddress_ = text;` - a buffer filled by a call and
then kept in a string. py2bin read it as a copy of a string, so nothing was
converted, nothing was constructed, and the C stage was handed a `char *`
where a struct goes.

The deducer reads one flat text: the body, the scope around it, and every
header pasted into the unit. Asked what `text` is with no position to be
nearest to, it answered with the *last* declaration of that name anywhere -
which is `string text;`, a member of the `path` class inside py2bin's own
`<filesystem>`. Making the no-position case take the first match instead - what
the comment there had always claimed it did - refused 36 corpus programs, so
that was put back; the two sites that read a body ask the body first and the
scope after.

Two more of theirs, both about the same table. `gethostname` joins the socket
entry points. And a vetted symbol called where *nothing* declares it is an
import now: the header that declares it is one the C++ stage consumes, so no
prototype reaches the C stage at all - and the table is the shape, so a
prototype would have added nothing to check against.

2184 tests, 591 programs against clang++, 11 projects, 3588 builds across
six targets.

### 0.9.13 - an argument that converts to the parameter

`std::string escapeJson(const std::string &value);` called as
`escapeJson(state)` where `state` is a `const char *`. C++ builds a string and
binds the reference to that; py2bin took the address of the pointer and handed
the C stage a `char **`.

The check that stops it was already written - a reference to a class binds to
an object of that class and only then - and it looked the parameter's type up
by where the argument stands in the *call* rather than by where the parameter
stands in the *declaration*. Those differ by one for every function that
answers an object, because the caller's space goes in front. So for exactly
the calls that return something, the check found nothing and the address was
taken anyway.

2184 tests, 590 programs against clang++, 11 projects, 3582 builds across six
targets.

### 0.9.13 - sockets, and a prototype without a keyword

Their program reached the *imports*: everything it is written in translates and
parses, and what was left was naming the entry points it calls.

Winsock is one of Windows' own libraries - `ws2_32.dll` ships with the system
and is bound by the loader - so its entry points belong in py2bin's import
table beside kernel32's, and not behind `--library`. That option is for a
component somebody else shipped, and it *carries the file beside the program*,
which for one of Windows' own is neither possible nor wanted: asked to do it,
the build went looking for a package to download and never came back. Twenty
of them are declared now, from `WSAStartup` to `inet_ntop`.

And a platform header declares its entry points as plain prototypes - `int
WSAStartup(WORD, LPWSADATA);` - with no `extern` in front. Only the `extern`
spelling became an import; this one was a function declared and never defined,
and the program was told to name a library for something that ships with the
system. It is checked against the same table, so a header that disagrees about
what the function takes is still refused by the disagreement.

`MAKEWORD` went in with them, and `MAKELONG`, `LOWORD`, `HIWORD`, `LOBYTE` and
`HIBYTE`: macros of the platform's that neither py2bin's `<windows.h>` nor any
fetched header had, so `WSAStartup(MAKEWORD(2, 2), &data)` read as a call to a
function nothing declares.

The last one is not about Windows at all. `std::string formatCode(const
std::string &digits)` and `result += digits[i]` - a container passed the way
every container is passed, and one of its elements appended. A reference is a
pointer here, so `digits[i]` read as pointer arithmetic and answered `string`,
and the append chose the overload that takes a whole string over the one that
takes a character. The pass that *writes* the subscript out already read it as
the container's own operator; the deduction agrees with it now, reading what
the operator answers off the prototype emitted above every call, since the
class body is long gone by the time the question is asked.

2184 tests, 588 programs against clang++, 11 projects, 3576 builds across six
targets.

### 0.9.13 - a flag set to a plain value

`std::atomic<bool> running_; running_ = false;` - the plainest line there is,
and py2bin had two things wrong with it.

A class that says how to be assigned *from this value* uses that. `atomic`
declares `operator=(T)`, and py2bin built an `atomic<bool>` from the `false`
first and then assigned that object over the member - which handed the
operator an object where it wanted a value.

And the pass that writes the operator call matched only a *name* on the right.
`false` is a `0` by the time it reads the statement, so the line was left alone
and the C stage was handed a struct being assigned an int. The address is taken
only where the operator wants an object; one taking a plain value wants the
value.

2184 tests, 586 programs against clang++, 11 projects, 3558 builds across six
targets.

### 0.9.13 - a member that is a reference

`WindowsTransport &transport_;` held by a session, and `transport_.start()`
inside its methods. C has no reference, so py2bin holds one as a pointer - and
it was then counted among the pointers, so every call on it was looked for as
`transport_->start()`, found nowhere, and reached the C stage as a member call
on a struct that has only data.

A reference is written the way an object held by value is written, with a dot,
and its address is `&this->transport_` - which the dereference every mention of
it gets, when the method is written out, turns back into the pointer it holds.
So it belongs with the members held by value and not with the pointers, at both
of the two places that sort them.

2184 tests, 585 programs against clang++, 11 projects, 3552 builds across six
targets.

### 0.9.13 - a walk over what a call answered

`for (wchar_t character : wideFromUtf8(text))` - walking over what a call
answered, which is how a program handles a string it has just converted.
Three things stood in the way.

The range was read as "everything up to the first `)`", so a range holding
parentheses of its own matched nothing at all and the loop reached the C stage
still written in C++. No pattern counts parentheses - a call inside a call is
two deep and a pattern written for one level misses it - so the header is
scanned to the `)` that closes the `for`. The header was read one code piece at a time, and a
literal in the range splits it into two - `widened("abc")` was half a header
either side of the string; read over the whole text with the literals blanked,
it is one match. And the call is made once now: a range-`for` becomes an index
loop that asks the range its size and then indexes it, so a call written there
would have been made once for the size and once per element, which is not what
the program says.

2184 tests, 584 programs against clang++, 11 projects, 3546 builds across six
targets.

### 0.9.13 - walking back from the end

`for (auto it = held.rbegin(); it != held.rend(); ++it)` - releasing keys in
the order opposite to pressing them, which is how a program undoes a sequence.

Everywhere else in this subset an iterator is a pointer, and a pointer's `++`
goes forward - so the one iterator that cannot be a pointer is the one that
goes the other way. Written as a small class instead, `it != v.rend()` asks a
method for an *object*, and a method answering one answers nothing in the C:
the caller provides the space and the callee writes through a hidden pointer.
The call needs a temporary, and a temporary is a declaration, which the middle
of a `for` header has no room for.

So the walk is written as what it means, the way a range-`for` already is: an
index counting down, and `*it` in the body is the element at that index. Only
that exact shape, which is the one way the walk is written.

The general fix was tried first and thrown away, which is worth saying. Opening
the loop up - condition at the top of the body, step left in the header so
`continue` still works - is correct on paper and produced a program that ran
and answered wrongly: the block it wrapped the loop in was a scope, and the
pass that destroys what a scope owns destroyed the container the loop was
walking. Everything after the loop saw it empty. A rewrite that can do that is
not worth having for an idiom that can be written out directly.

And `const std::vector<T> &` - how nearly every container is passed to a
function - had the words in front of the type read as part of its name, so the
class asked about was `const vector__int`, which nothing declares. `auto n =
held.size();` on such a parameter had no type at all, and the `auto` reached
the C stage as a storage class.

2184 tests, 583 programs against clang++, 11 projects, 3540 builds across
six targets.

### 0.9.13 - an array of pairs written out

`const std::pair<const char *, WORD> values[] = {{"control", VK_CONTROL},
...};` and a range-`for` over it. Two things, and neither was about pairs.

An element written as `{a, b}` is what that element is built *from*. py2bin
read the constructor-call spelling - `A xs[2] = {A(1), A(2)}` - and took
anything else for an object already built, so the copy came out as `values[0]
= *&{"control", 17}`, which is not an expression in C or anywhere else.

And the extent of an array is read from its declaration, which is how a
range-`for` over a plain array knows where to stop. The type had to be a
single word for that to be found, so one written with template arguments was
not - and `values` was taken for a container and asked its `size()`. The
count is read to the brace that closes the list now, rather than to the first
`}` in the text: an element may be a list of its own.

2184 tests, 582 programs against clang++, 11 projects, 3534 builds across
six targets.

### 0.9.13 - a table written out as a list

`static const std::map<int, WORD> table = {{0x28, VK_RETURN}, ...};` - how a
program writes a small lookup table out, and py2bin had none of it.

A brace list fills a container that takes `push_back`, and a map or a set
takes `insert` instead; what a pair in the list means for a map is the value
the key stands for, so it becomes `table[key] = value`, which is what a fresh
map does with that list.

Two things underneath. The splitter that reads a comma-separated list counted
parentheses and brackets and not braces, so `{{1, 10}, {2, 20}}` came apart at
the comma *inside* an entry - a comma inside braces is never a separator, and
now it is not read as one anywhere. And a declaration that begins with `const`
is still a declaration: read from the `const`, its type was `const`, no class
of that name takes anything, and the list was left standing for the C stage to
refuse. The same word had been hiding a brace-initialised declaration from the
pass above it.

The pass that writes out an object-valued `?:` was tightened at the same time.
It took the class from whichever arm it could read, and `found == table.end()
? 0 : found->second` - where the second arm could not be read at all - gave a
number the class the deduction had fallen back on. Both arms have to answer,
and answer the same class.

2184 tests, 581 programs against clang++, 11 projects, 3528 builds across six
targets.

### 0.9.13 - a file read whole, through a range

`std::vector<uint8_t> held((std::istreambuf_iterator<char>(file)),
std::istreambuf_iterator<char>());` - how a program reads a file whole, and
py2bin had none of the three pieces it needs.

`istreambuf_iterator` is a class holding the stream, handing out one character
at a time through the stream's own `get`; the empty one is the end, and two of
them compare equal when both are spent. `vector` takes a range now, written
over `!=` and `++` and nothing else - which is all an input iterator promises,
so a pair of pointers works there too.

And the piece under both: a template *constructor* inside a class. py2bin
expands a member template from the calls that name it, and a constructor is
never called by name - so it was refused as "a template written inside a class
has to be a member function". The sites are the declarations that build one,
and each copy is an ordinary constructor of the class, told from the others by
what it takes.

2184 tests, 580 programs against clang++, 11 projects, 3522 builds across
six targets.

### 0.9.13 - a directory made all the way down, and an object asked whether it is true

`std::error_code error; std::filesystem::create_directories(directory,
error);` - how a program asks for a directory, does not mind one being there
already, and does not want a throw either. Four things py2bin did not have:
`<system_error>`, the plural `create_directories`, the overloads that report
through an error rather than throwing, and `temp_directory_path`. The error
holds the number the platform answered with; `message()` says only that
something failed, because py2bin has no table of what a system's numbers mean
and will not invent text.

`directory /= L"SidecarBridge";` - the same member `directory = directory /
x` calls, written the other way, and the operator table had no name for `/=`
at all.

And the one this turned up on the way: `if (file)`. C++ says a condition
converts what it is given to bool, and for an object that is the class's own
conversion - the same one `while (in >> n)` uses once the stream has answered.
py2bin asked it only for a *call* to one of the class's operators; an object
standing in a condition by itself reached the C stage as a struct, which
refused it. Now every place a condition is asked: an `if`, a `while`, in front
of a `?`, either side of `&&` and `||`, and `!` where the class writes no
`operator!` of its own.

Both new passes were caught out by the corpus before they were pushed. The
first read `struct B : A {};` - a colon, a class name, a pair of braces - as
an empty object and took the base out of the class. The second read `&&
this->held` as asking `this` whether it was true and then reaching through the
answer, because the lookahead that excluded `.` did not exclude `->`.

2184 tests, 579 programs against clang++, 11 projects, 3516 builds across six
targets.

### 0.9.13 - an empty object where a value goes

`return written > 0 ? made : std::string{};` - two shapes at once, and py2bin
had neither.

`string{}` is a value of that class, built empty, standing where a value goes.
C has no such expression: an object needs somewhere to live. So it is declared
at the top of the statement and named where the braces were - which is safe to
lift out of an arm of a `?:` precisely because there is nothing inside the
braces to evaluate.

Then the conditional itself. py2bin's C stage lowers one through a slot
holding a single machine word, so two structs are refused there rather than
half-copied. What C++ means is nothing harder - one of the two, whichever the
condition picks - so where the whole answer is a conditional it is written as
that: an object of the type, an `if` that gives it one answer and an `else`
that gives it the other. Only there. A conditional inside a larger expression
would have to be lifted out of it, and lifting changes when the arms are
evaluated, which is the one thing about `?:` a program can depend on.

2184 tests, 577 programs against clang++, 11 projects, 3504 builds across
six targets.

### 0.9.13 - what a fetched header asks of the core it is built on, again

Their build reaches the C stage's reading of every header their program
includes, and each of these stopped it. A one-file probe that includes the
same seven headers and nothing else builds in a minute where theirs takes
twelve, which is what made this round go at all.

`DECLARE_INTERFACE_(IQueryAssociations, IUnknown)` - the older way of writing
what a generated header spells `MIDL_INTERFACE`. In the shape the macros
around it already take here, where `PURE` is `= 0` and `STDMETHOD` is a
virtual, that is a class deriving from another with pure virtual methods,
which is what COM is. `__WINE_MALLOC` and `__WINE_DEALLOC(f)` say how a
function behaves and nothing about its declaration, so they say nothing here.
`LSTATUS`, `REGSAM`, `ACCESS_MASK`, `LPTHREAD_START_ROUTINE` and three structs
a prototype names and nothing defines - declared and not defined, which is
what the SDK's own forward-declaration blocks do.

Two were py2bin's own headers being thinner than Windows'. `objbase.h` brings
COM's interfaces with it there, and here it brought only the four calls that
start one - so a header including it for `LPMONIKER` met a word where a type
goes. And the pointer typedefs COM spells - `LPMONIKER`, `LPDATAOBJECT`,
`LPSTREAM` - were written in `<objidl.h>`'s C branch alone, where the C++
stage never reads them; a header names one in a prototype whichever way it is
being read. `LPUNKNOWN` was the same in reverse: py2bin's C `<unknwn.h>`
declares it and py2bin's C++ one did not, and since the C stage does not paste
that header a second time once the C++ stage has, the name has to arrive from
there.

Also: a vetted external symbol declared twice. C allows it outright and the
path a prototype without the `extern` keyword takes had always allowed it;
the path an `extern` of a vetted symbol takes had not, so a program that
included two headers naming `QueryPerformanceCounter` was refused. Both
declarations are checked against the same table, so a header that disagrees
about what the function takes is still refused - by the disagreement.

And one that was py2bin's own mistake, found by their build and reproduced by
nothing smaller. A member template's copies are written where the pattern
stood; the pass that writes them also rewrites every call site to name the
copy it wants, and a call site *above* that point moves it. The copies landed
in the middle of the method before them and cut it in half - `return
this->ptr_ != oth`, and then a function head where the rest of it should have
been. The place is a mark carried in the text now, so nothing can move it out
from under them.

2184 tests, 576 programs against clang++, 11 projects, 3498 builds across six
targets.

### 0.9.13 - a file open for both at once

`std::fstream file(path, ios::binary | ios::in | ios::out);` - which is how a
program fills a file in at an offset as the pieces of it arrive, and neither
of the two streams py2bin shipped can do it: one only reads, and the other
empties the file to write it. That pair of flags keeps what is there and does
not create the file, which is what C++ says of them, so the open underneath
has a third way of being asked - `OPEN_EXISTING` with both accesses on
Windows, plain `O_RDWR` elsewhere.

`fstream` has one position, not the separate read and write cursors C++
describes, so `seekg` and `seekp` are the same move. A program that alternates
the two on one stream would notice; one that fills a file in at offsets, which
is what this is for, cannot. That is said here rather than left to be found.

`streamoff`, `streampos` and `streamsize` are declared with it. A program
writes `file.seekp(static_cast<std::streamoff>(offset))`, and a cast to a type
nothing declares is not a cast.

2184 tests, 575 programs against clang++, 11 projects, 3492 builds across
six targets.

### 0.9.13 - what a smart pointer stands in front of

`session->transfers[id]` where `session` is a `shared_ptr<Session>`. A smart
pointer is a class held by value whose one member is a raw pointer, so the
table of what an object holds said `session` had no `transfers` at all - what
a program names is on the other side of `operator->`. Three things went wrong
for want of that one hop, and none of them looked related.

Nothing could say what `session->transfers[id]` *was*, so the brace list
assigned to it had no type to be built as. The pass that turns a subscript
into a call finds its receiver by the name it is reached by, and there was no
such name, so the C compiler was handed `[...]` on a struct and read it as
pointer arithmetic. And a method on a member reached that way -
`session->marks.push_back(3)` - was written out only after the arrow itself
had become a call, by which point no pass finds a receiver that is not a name;
it is written where the arrow is, against the pairs the body actually spells
rather than against every member of every class.

2184 tests, 574 programs against clang++, 11 projects, 3486 builds across
six targets.

### 0.9.13 - a list of values given to whatever holds them

`session->transfers[id] = {path, size, 0};` - a brace list on the right of an
assignment, where the braces mean the type on the *left* and C has no brace
list in an expression at all. It is built into an object a declaration can
hold and then assigned, which is what the C++ says one step later. The type of
the left is read the same way any other type here is, so it works on a
subscript of a map as readily as on a name.

Reaching that turned up two things underneath it. `State s = {"a", 5, 0};` -
a declaration written with the `=` C has always written one with - was not
read at all: the pass that reads brace initialisers matched only the form
without it, so the declaration went past untouched and the C stage met a
`std::string` member being handed a pointer where its own struct goes. And
that is the second thing: C++ copy-initialises each member from the value
written for it, so a member that is a class takes the constructor its value
chooses. An aggregate whose members are not all numbers is now built one
member at a time; what the list does not reach is value-initialised, which is
the default constructor for a class and a zero for anything else.

And a member of a multi-word type is one member. `long long size;` read as a
member called `long` of type `long`, so the table of what a class holds said
there was no `size` - and every member after the first of such a type went the
same way. That table is what says which overload a call on a member wants, so
it has been quietly answering "no such member" for `long long`, `unsigned long
long` and `long double` all along.

2184 tests, 573 programs against clang++, 11 projects, 3480 builds across
six targets.

### 0.9.13 - a name a declaration takes from its type

`std::filesystem::path path = directory / safeName;` - the class is called
`path` and so is the variable, which is what a program does when the name is
the obvious one. C has always allowed it: a declaration takes the name away
from whatever had it, so from there on `path` is the variable and not the
typedef. py2bin read the next statement as another declaration whose type was
`path` and stopped at the `=`.

The C stage now knows what each open block has declared as an object, and a
typedef name that something here has taken is not a type any more. A block
gives the name back on the way out; a `for` clause is a block of its own; and
a parameter takes the name from its type for the whole body. What cannot be
shadowed is a keyword, which is why `int` is safe.

The rule cuts both ways and that is the point: `count count = 2;` followed by
`for (count count = 0; ...)` is refused now, because by then `count` is the
variable - which is what clang says about it too.

2184 tests, 572 programs against clang++, 11 projects, 3474 builds across
six targets.

### 0.9.13 - which thread is this, a class inside another, and a class that is only its table

The two questions every program that starts a thread asks, and `<thread>` had
neither answer. `if (worker.joinable() && worker.get_id() !=
std::this_thread::get_id())` is how you guard a `join` against joining
yourself, and the file stopped there with the namespace still spelled out in
the C. The identity is asked for by name and is not the handle: Windows hands
out a handle, two handles to one thread are different numbers, and comparing
those would have answered "not me" every time - which is the answer that turns
that guard into a deadlock. `sleep_for` and `sleep_until` came with it, the
second reading the clock so a loop that paces itself does not drift by however
long its body took, and `<chrono>` grew the arithmetic that goes with it: a
count where a duration is written, and a moment plus a length.

`std::thread t(work);` on a plain function taking nothing had never worked. It
was read as a callable object, so the address of the *function* was passed as
though it were the address of a variable holding one - and it never got that
far, because the type that needed had no name: the name of the function is
what the typedef is written for, and this pass had already taken it out of the
text. The trampoline calls it by name.

`std::thread::id` is a class of its own that `thread` names with a typedef,
rather than a class written inside `thread` - and finding out why fixed
something older. A class written inside another is lifted out and every bare
mention of its short name rewritten to follow it. That rewrite ran over the
whole file, so a struct further down with a *member* called `tag` had its
member renamed too and the program was told its own struct held no such thing.
The bare name means the nested class only where the outer one is in scope:
inside its body and inside a method of it defined below.

And a class with virtual methods and no data of its own was sixteen bytes
where C++ says eight. C has no empty struct, so py2bin adds a byte to one -
and the test for "empty" asked whether there were any data members rather than
whether anything at all had been written, so the byte went in beside the
pointer to the table. Every class below it was eight bytes too big. Nothing
failed: py2bin lays out both sides itself and was consistent with itself, so
the only symptom was `sizeof` answering wrongly. COM's `IUnknown` is exactly
that class.

Which is also how the last one showed up. py2bin's own C++ headers were not
named as supplied to the C stage, so a program that reached `unknwn.h` through
a fetched SDK header got COM's root twice: a class with virtual methods from
this stage and a struct holding a pointer to a table from that one. Which
names those are is asked of the C stage rather than listed.

2184 tests, 571 programs against clang++, 11 projects, 3468 builds across
six targets.

### 0.9.13 - an array of a fixed size, and the braces C lets you leave out

`std::array<uint8_t, 1500> buffer{};` is how a program asks for a receive
buffer on the stack. py2bin shipped `<array>` as a one-parameter template
holding a pointer and a count, on the belief that the size could not be a
template argument - so any program spelling the type the way C++ spells it,
with two, met a name that did not match, and one that got past that read and
wrote through a null pointer. It can be a template argument: `T items[N]` is
written out per instantiation like any other member. `array<T, N>` is now N
elements and nothing else, so `sizeof` answers what C++ says and there is no
allocation behind it. No constructor either, which makes the braces an
aggregate's.

Those braces are read in two places now. A declaration whose type is still
spelled with its arguments is not one any pass can take apart - `array<uint8_t,
2>` is not one name - so the brace initialisers are read again once the copies
of the templates have been written out and it is. After the list initialisers
rather than before: a container that takes `push_back` has its list turned
into pushes first, or `vector<int> v{1, 2}` would have become a struct
initialiser for a pointer and a count.

And underneath, the thing C has always allowed and py2bin did not: the inner
braces left out. `struct S a = {1, 2, 3};` where the first member is an array
of two fills that array and then the member after it - a value standing where
an aggregate goes is not the aggregate, it is the first thing inside it, and
as many values as it needs are taken. py2bin counted one value per member and
refused. The braces are put back before anything reads the list, so every
check below still sees one value per member and none of them had to learn
about it.

2184 tests, 568 programs against clang++, 11 projects, 3450 builds across six
targets.

### 0.9.13 - a thread handed an object that has to be built

`std::thread t(handle, session, 3);` where `Session` has one constructor and
it takes arguments. A platform thread is given one pointer, so py2bin writes a
small class holding what the call was given and hands that over; the class was
*assigning* its members, and a member whose class is never built empty cannot
be brought into existence and then filled in, so the build stopped on a class
the program itself never default-builds.

Writing an initialiser list on that constructor does not help, because by the
time threads are rewritten the pass that converts initialiser lists has
already run, and a list written here would still be a list when the class is
read. The pack's constructor is now written directly in the form that pass
leaves behind, so its members are built from the arguments rather than
assigned afterwards. The same holds for a thread started on a method, where
the object it is called on is the first thing the pack holds.

2184 tests, 566 programs against clang++, 11 projects, 3438 builds across
six targets.

### 0.9.13 - a header read for its macros, and the global one a local hides

`char text[INET_ADDRSTRLEN];` met a name nothing had defined. The header that
defines it is taken by the run that preprocesses a branching header - that run
expands what it includes inside itself, so its declarations arrive through
that run's answer and its macros die with it. The header is now read a second
time, by the C stage, for its macros alone: it is named in a `#pragma py2bin
supplied` line, which marks it as one whose declarations are already here, and
what that run reads of it is not emitted again. What such a header includes in
turn is dropped with it.

Three things had to be true for that to work. A struct defined twice with the
same members is the same declaration and not an error - py2bin pastes the
headers itself, so one file can arrive by two routes. A name this text
declares as a type wins over a macro of that name in a header being read only
for its macros: Windows writes `#define X509_NAME ((LPCSTR) 7)` and OpenSSL
declares a struct of that name, which turned into `typedef struct
X509_name_st ((LPCSTR) 7);`. And a name the program *calls* keeps its macro,
since `FD_SET` is both a type and the macro that fills one.

`::socket(...)` - the global one, said so because a name nearer than it would
otherwise win, which is what a program does when it keeps a socket in a
variable called `socket`. C has no such qualifier, so it comes off; and a call
on a local that cannot be called at all reaches the function of that name,
which is the only reading a C compiler would take either.

2184 tests, 565 programs against clang++, 11 projects, 3432 builds across six
targets.

### 0.9.13 - the C stage meets the same project

Where the last round left the SidecarBridge Windows companion, the C++ stage
was done with it and the C stage had its turn. What that found:

`typedef int (OSSL_CALLBACK)(const OSSL_PARAM[], void *);` - a typedef of a
function type, written twice a few lines apart, which is how OpenSSL declares
its callbacks. The second time the name is a type already, so the parentheses
read as a parameter list of one type declaring nothing and the reader asked
for an identifier. A lone name in parentheses is a declarator.

A header the run that preprocesses a branching one had already taken was
pasted a second time by the outer run, so every struct in it was defined
twice. The two are kept apart now - which of the search path's headers a
branch took is not the same question as which of py2bin's own were supplied,
and a project that vendors a header py2bin also ships still gets its own.

A `unique_ptr` with a deleter of its own, which is how a program holds
something a C library made. A nested class declared inside a class and
defined below it, `struct Owner::Session { ... };` - the lifting moves a class
written *inside* another and never saw this one, so nothing declared the type
at all. A lifted class now sits directly above the class it was written in
rather than at the top of the file, where one holding a
`std::filesystem::path` stood above the header that declares a path.

The input structures a program sends to move the pointer or press a key -
`INPUT`, `MOUSEINPUT`, `KEYBDINPUT`, `SendInput` and the flags - which is the
whole job of a remote-control host and which py2bin's <windows.h> did not
declare.

A closure captured what its own body declared: a lambda writing
`std::lock_guard lock(m);` of its own, inside a function that also had a
`lock`, captured the outer one. A declaration opening with `mutable` had no
type this reader could see, and the first member under each `public:` had
none either - the label has no `;` of its own and came through glued to it.

And two that were quiet. `const string s = t;` came out as `conststruct
string s;`, because the keyword in front of the type was optional in the
pattern but the space after it was not. And the table of brace depths counted
every brace in the raw text, so `payload << "}"` read as a scope closing and
from there every depth in the file was one too few: a function written after
it was taken for a nested one, and what was rewritten as its body was
somebody else's.

2184 tests, 563 programs against clang++, 11 projects, 3420 builds across six
targets.

### 0.9.13 - a real Windows project, built from its own repository

The SidecarBridge Windows companion - a WebView2 shell over an encrypted
socket transport, four sources and thirty headers - was fetched from its own
repository and built with py2bin, and each error it stopped at was fixed
here. What that found, in the order it found it:

A fetched header set is taken as far as the header asked for reaches, so
`openssl/hmac.h` beside the `openssl/evp.h` just fetched was not there yet -
and the search for it started again at the index, which offered a Blake2
package and an HMAC middleware for ASP.NET. Where a component came from is
written down beside the headers now, and the sibling is asked of that.

`<iterator>` is shipped: `size`, `empty`, `data`, `begin` and `end` over a
plain array, `distance`, `advance`, `next`, `prev` and `back_inserter` over
the pointers this subset's iterators are. Writing it needed the template form
the standard library asks a length with - `long size(T (&a)[N])`, an array
taken by reference with its bound deduced - which the reader had never seen a
function in, and which a plain `C &c` must decline for an array or the
container form wins and asks an array for a `size()`.

`std::make_shared` and `make_unique` are shipped, and `auto session =
make_shared<Session>()` is read: a thread handed that session could not say
what it was being given, because the copy of the template it answers with had
not been written yet. `std::to_wstring` is shipped. `std::string` takes a
range of bytes - a `vector<uint8_t>`, which is what arrives over a socket -
and a path takes a wide string on its right.

A conversion operator is read by the grammar rather than by a list of type
names: `operator uintptr_t() const`, which is what `std::atomic<T>` becomes
when a program holds a socket in one, was refused as an operator nobody had
heard of because <cstdint> belongs to the C stage and its names never reach
the C++ one. Those names are asked of the C stage now wherever a type is
weighed, so an `int64_t` written to a stream reaches the form for `long
long` - which the shipped streams now have, along with every other width.
Given only `int`, `to_string` printed the bottom half of a file offset and
the program carried on. A literal is sized by its suffix and its value for
the same reason.

A lambda with a capture-default captures what the enclosing function was
given, not only what the body declares - and a name the lambda is given
itself is not a capture at all. `&r` on a reference to something that is not
a class is the pointer it already is. A brace initialiser on a parameter,
`const string &digest = {}`, is a value: zero for a number, an object at file
scope for a class - and the brace of one is not the brace that opens a body,
which is what the class reader had taken it for.

Which overload a call means is decided from what the body knows the argument
to be, not from a search through every header the file pastes in. `offset`,
an `int64_t` the lambda was given, was answered with a struct field of that
name in a Windows header; `token`, a string, with a WebView2 struct. A class
reference passed where a value is taken is that object. A bare call to the
class's own method, written to a stream, is given its receiver so the value
it answers gets somewhere to live.

And one bug worth naming on its own: a static member's bare name was rewritten
across the whole file rather than inside the class that declares it. It had
never bitten because no shipped class had a static named like an ordinary
local - until `<fstream>` arrived with `ios::out`, and every local called
`out` in every unrelated program became a file-mode constant of a type it
never had.

2184 tests, 560 programs against clang++, 11 projects, 3402 builds across six
targets.

### 0.9.13 - a member given a value in braces, and four other things a class body holds

`std::atomic<bool> running_{false};` stopped a build with "cannot read the
member": C++11's brace initialiser on a data member arrived at the class
reader, which met the brace before the semicolon and asked the method reader
what `running_` returns. A brace there opens a value, not a body. Every shape
is read now - an atomic, a plain number, a string, an aggregate, a container
empty or given a list, a pointer, a class with a constructor taking two, an
array - and what the braces mean is decided where the constructor is written,
by the member's type: the member's own constructor called with them, a copy,
a zero, or the pushes an initializer_list stands for. Where the class wrote
no constructor at all, one is written, since otherwise there was nowhere to
apply the values and the members held whatever the stack did. Two passes that
rewrite a local's braces had been rewriting members' too: a member became a
statement in the middle of a class body, which read back as a member function
returning nothing while the member itself left the struct - a silent change
of every offset below it. Both now leave a member's braces to the reader that
knows the types. A pointer to a function is also a member of the table that
resolves a bare name to `this`, so a method can call one.

`Op (*p2)(int) = pick;`, with `Op` a typedef of a pointer to a function, was
refused with "expected a type name, found 'Op'". The typedef py2bin writes
for a function's own type went to the top of the file, above the author's
typedef it names, and the C stage refused a line nobody wrote. Each written
typedef now goes directly after the last declaration it names, and a template
copy taking one goes below the typedef it takes - the two are written by
different passes, and neither could see what the other had placed.

A `continue` inside a `switch` inside a loop left the loop body's objects
undestroyed. A switch is where a `break` stops and not where a `continue`
does, and reading it as the boundary for both meant a destructor with a side
effect never ran. The two jumps are told apart now, and the walk outward
stops at the body each one leaves.

Prose inside `#if 0` holding one apostrophe - "doesn't", the way a header
explains what it has switched off - made the C++ stage report an `#if` that
was never closed: the reader opened a character constant on the apostrophe
and swallowed the `#endif`, and everything below went dark. A raw string
literal `R"(a "b" c)"` reached the C stage as two literals; raw strings are
cooked into ordinary ones before anything is lexed. An indented `#ifdef`
inside a class body escaped the by-name refusal its unindented twin gets and
died later saying nothing useful; the refusal is anchored on the whitespace C
allows in front of a directive.

2184 tests, 555 programs against clang++, 11 projects, 3372 builds across six
targets.

### 0.9.13 - OpenSSL through py2bin: a declarator, a library that was named and dropped, and a DLL found by its component

A program that includes <openssl/evp.h> now builds through py2bin. The C
stage reads a function that returns a pointer to a function - `int
(*BIO_meth_get_write(const BIO_METHOD *))(BIO *, const char *, int)`, of
which OpenSSL's headers hold eighteen - where before it refused the shape by
name; `extern int (*handler)(int);` reads too, and a parameter written as a
function, `int apply(int f(int), int x)`, is adjusted to the pointer C says
it is. `--library` was accepted, recorded, and then dropped by the darwin
and linux back ends: every import was bound to libSystem and the build said
"done", and dyld refused to start the program; linux left the name out of
DT_NEEDED. The library a program names is now its own LC_LOAD_DYLIB, or a
DT_NEEDED entry, and the symbol binds to it. A library named by its path -
`--library /opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib` - was read as a
file beside the program, listed as carried, and the one-file step deletes
what it carried: it would have unlinked the installed library. It stays
where it is now. An import whose prototype passes or answers a `double`
goes through the floating registers on arm64 and x86-64 both; before, an
integer argument to a `double` parameter built and printed wrong numbers,
and a `double` result died on an internal message. A `float` at an import
is refused by name. The header cache is consulted before the network:
`openssl/evp.h` is kept under the name it is included by, and the check
that looked for the stem alone asked the index again on every build. When
the fetched headers come from a source repository that ships no library,
`--auto-fetch --library libcrypto-3-x64.dll` finds the DLL in the packages
of the component the headers are about, reading each package's directory
through an HTTP range request and taking the one member out by its own
range with the CRC checked - eight megabytes of a package too large to
download whole. With no `--library`, the refusal lists what could be named,
package by package; py2bin does not pick a DLL for headers of another
version, since the first that exports the symbol is a 1.1 debug build. The
refusal spells the name the way the target's loader reads it, and a `.dll`
named on a darwin or linux build is refused where it would be used.

Two things checking that round found beside it. A C++ data member
whose name sits inside parentheses in any shape but the plainest - `int (*
const op)(int)`, `int (*ops[4])(int)`, `int (*(*get)(int))(int)` - was read
as a method and left out of the struct, which was laid out without it:
sizeof was 8 where clang says 24, and every offset after it was wrong with
nothing said. Every such shape is a member now, the name found after the
stars and before the bounds, so `int (**pf)(int)` and `int (*two[2][3])(int)`
read too; a comma list borrows the specifiers alone, so `int (*f)(int), *p`
makes p an `int *` and not a second pointer to a function; and a method
whose result is a pointer to a function is refused by name. And `std::cout << s` with `s` a
`std::string`, the most ordinary line of C++, was refused: the shipped
<iostream> had no overload for it. It has one. 2156 tests, 549 programs
against clang++, 11 projects, 3336 builds across six targets.

### 0.9.13 - files as streams, a thread given arguments, and three linkage blocks

<fstream> is shipped: ifstream and ofstream over file helpers beside the
<filesystem> ones - kernel32 on Windows, the open, read, write and lseek
system calls elsewhere, with Darwin's and Linux's open flags told apart by the
target - reading a block at a time into a buffer, since py2bin's string holds
255 characters and a file read into one would have been cut without a word.
`std::thread t(&Bridge::run, this, 80)` and a lambda started with arguments
are written out now, the object or callable held by address and the arguments
packed beside it; before, only a callable on its own, a member and its object,
or a free function with arguments were. A call through a pointer to a callable
read the callable's class from the last declaration of that name anywhere in
the unit, so two threads each started with its own lambda both ran the second
lambda's operator; the reader is asked from where the call stands now, and the
nearest declaration before it answers. The strip that takes `extern "C" { }`
apart searched on from past where the brace had been, in text that was
shorter now, so of three blocks in a row - OpenSSL's headers open them so -
the second reached the C compiler. OpenSSL's headers now read as far as a
function returning a function pointer, a C declarator form the C stage does
not implement yet. 2127 tests, 543 programs against clang++, 11 projects,
3300 builds across six targets.

### 0.9.13 - what a fetched SDK header expects of the core it is built on

`FMTID` in <propidl.h> was the first of a series: every fetched SDK header
leans on the core py2bin ships in place of <windows.h>, <wtypes.h>, <objidl.h>
and <oaidl.h>, and the core was written for what the corpus had needed.
<wtypes.h> now declares the automation aggregates - CY, DECIMAL, BLOB,
CLIPDATA, SAFEARRAY - and the RPC wire shapes, at the SDK's sizes; VARIANT is
its real twenty-four bytes with its members by name, where it had been a
sixteen-byte layout that would have read `rgvarg[1]` from the middle of the
first argument; DISPPARAMS and EXCEPINFO are laid out beside it. <windows.h>
includes <string.h> and <ctype.h> as the SDK's <winnt.h> does, and declares
the GDI font types. The two stages share one text for <objidl.h> and
<oaidl.h>, so the C++ spelling of IDispatch, IClassFactory, IPersist and its
descendants, IEnumUnknown, IEnumString, IMalloc, IAdviseSink, IErrorLog and
IPropertyBag is there for a generated header to derive from - and a branching
header's own preprocessor run hands those headers back to the C++ stage
rather than emitting the C tables, which is why <msxml.h>'s `IXMLDOMNode :
public IDispatch` could not find its base. `typedef class X X;` is a struct
typedef, and a typedef to a pointer to a same-shape struct is accepted as its
struct is. 2127 tests, 540 programs against clang++, 11 projects, 3282 builds
across six targets.

### 0.9.13 - a second spelling of the same struct

A WebView2 shim writes `typedef struct __webview2_rect { long left; ... }
RECT;` and py2bin's <windows.h> writes `typedef struct tagRECT { LONG left;
... } RECT;` - the same members at the same offsets, and the tag the whole of
the difference. C says two types, and py2bin said "'RECT' is already a
different type". A typedef redeclared to a struct of the same shape - every
member the same name, type, offset and bitfield placement, the whole the same
size and alignment - is taken as another name for the type already there
now, and a pointer to either tag is a pointer to both. A struct of another
shape is refused as before: that one would lay the program out two ways.
2126 tests, 539 programs against clang++, 11 projects, 3276 builds across
six targets.

### 0.9.13 - a socket header included twice, and the shape of what it declares

`#include <winsock2.h>` and then `<ws2tcpip.h>`, which includes the first:
both branch on `__cplusplus`, so each was preprocessed alone before it was
pasted, and the run for the second expanded the first again inside it. The
unit held `WSAECOMPARATOR` twice, and the C compiler said "duplicate
enumerator 'COMP_EQUAL'". That run now reads a header the C++ stage already
pasted for its macros only and drops what it declares, and reports the ones it
did expand so a later direct include is skipped in turn. Behind that error
stood everything a socket header declares. `__declspec(align(8))` and
`__attribute__((aligned(N)))` are laid out rather than refused - a member
starts at the next multiple of the larger of its own alignment and the one
asked for, and a struct is padded to the strictest - checked against clang on
eight shapes in both spellings. A decoration's parentheses, and a `sizeof` in
an array bound, no longer make a struct a class. Hoisted enums, unions, plain
structs and typedefs go out in the order they were written, which is valid C
whenever the C++ was (a union of plain structs held by a later plain struct
had no order both groups could satisfy); an anonymous `typedef enum` is
hoisted at all. `typedef struct Counter { ... } Counter_t, *PCounter;` keeps
its aliases, which now name the class everywhere. `__extension__` is nothing
here, as it is to GCC, and Wine's `WINELIB_NAME_AW` stands beside mingw's
`__MINGW_NAME_AW`, since the header index serves Wine's winsock. An include
written in a comment is no longer taken for one. 2124 tests, 539 programs
against clang++, 11 projects, 3276 builds across six targets.

### 0.9.13 - a local seen from the block below, and a literal holding a brace

`text.find(quotedKey)` inside an `if` chooses among the forms of `find` by
the type of `quotedKey`, declared in the body around the block. A block was
handed that body's objects by name but not its text, and the reader that
types an argument reads text - so the choice could not be made, and a real
program was refused with "cannot tell which is meant by `quotedKey`". A scope
now declares every object it knows where the reader looks, after its own
text and before the file's. And a string literal that holds a brace, a
semicolon or a quote - `"{\"k\": 1}"`, which is how a program speaks JSON -
no longer stops the pattern reading `T name(args);`, nor cuts a class member
at the brace inside its initialiser; `string s = raw;` from a `const char *`
is the construction it is; and `"<" + key` - a literal on the left of an
object - is given a name of the object's class first. 2124 tests, 534
programs against clang++, 9 projects, 3246 builds across six targets.

### 0.9.13 - a program squared

Naming the members of members made a 900-line program take two minutes to
translate where it had taken sixteen seconds: every member of every known
object, and every member of those, was named whether or not the body ever
reached it, and every pass after that walked the names it was given times the
methods of their class - 2.7 million calls of one rewriter. Only the paths the
text in hand actually spells are named now. Same output, sixteen seconds
again; a C++ build of a real program that was interrupted for taking too long
is what found it. A stress program generator writes such a program and times its
translation, since the corpus of small programs cannot see this class of
regression. 2124 tests, 532 programs against clang++, 9 projects, 3234 builds
across six targets.

### 0.9.13 - a callback nobody set

A class keeping an optional callback asks `if (onMessage)` before calling it.
py2bin rewrote that test only while filling the holders of a signature some
lambda had been assigned to, so a signature no lambda in the program ever
filled was skipped whole and the test reached the C as a struct in a
condition. The holder is asked whether it holds anything either way now, and
in the other spellings a program writes the question: `cb ? cb(x) : x`, and
`cb && ready` inside an `if`. 2124 tests, 532 programs against clang++, 9
projects, 3234 builds across six targets.

### 0.9.13 - a break that destroyed the whole function, and members of members

`break` and `continue` ran the destructors of everything the enclosing
function had built, not only what the loop declared: the loop boundary was
implied by the objects a loop body declared, so `for (...) { if (x) break; }`
had none, and a vector declared before the loop read as empty afterwards -
silently. A `switch` was not a boundary at all. The boundary is explicit now.
Found by building a program shaped like a real sidecar bridge: a settings
object inside a bridge object, wide strings, a lambda in a `std::function`
member, a map of routes, a `switch` on an enum class. Everything reached
through a member of another object now translates where a local did:
`b.v[0]`, `b.m["k"] = 1`, `b.s.name() + "!"`, `settings.root() / leaf`,
`s.title += "!"`, and the same two and three members down. `this->x` is typed
by the class whose method is being read, not by the first `this` in the file.
py2bin's `wstring` gained what `string` had - indexing, the comparisons,
`find`, `rfind`, `substr`, `append` - and both gained iterators and a
constructor from two of them, so `std::wstring(s.begin(), s.end())` widens and
`std::string(w.begin(), w.end())` narrows; `path` takes a `std::string` and
joins with one and with a `path`; `string::iterator` no longer reads as a
range-for. An array member is a pointer to its element where a value is
wanted. When no overload takes what an argument is, the refusal now says what
the argument is and what the forms take. 2124 tests, 531 programs against
clang++, 9 projects, 3228 builds across six targets.

### 0.9.13 - an object given its value where it is declared

`std::string dir = "x";` at file scope matched none of the shapes the
file-scope reader knew and reached the C as a struct with a string initialiser;
`std::string name = "x";` on a member was written into the constructor as a
plain assignment of a `char *` into a struct. Both are the construction C++
says they are now, chosen by the value's type. 2124 tests, 524
programs against clang++, 9 projects, 3186 builds across six
targets.

### 0.9.13 - two paths compared, and what a class was said to hold

py2bin's `path` had only `/`, so `a == b` on two paths was refused as a
comparison of two structs. It has the six comparisons now. Writing them found
that the table of a class's members was mostly its methods' locals: the body
was split on `;` whole, and an access label shares its piece with the member
after it, so the first member under every `public:` was dropped - `path`'s
`text`, `string`'s `buf` - and `o.text` had no type. 2124 tests, 523
programs against clang++, 9 projects, 3180 builds across six
targets.

### 0.9.13 - an overload chosen by what a method answers

`path(transferDirectory.c_str())` was refused: three constructors take one
argument, and the chooser could not tell which. It had read the receiver and
then asked what `string::c_str` answers by finding the class body in the text -
which, by the time an overload is being chosen, has been taken apart. The
methods are still declared above the call under the names the translator gives
them, so that is what it reads now. 2124 tests, 522 programs against
clang++, 9 projects, 3174 builds across six targets.

### 0.9.13 - a header of your own that asks for a C++ header

A project's own `<fstream>` on the search path, with an `#else` in it, asked for
`<filesystem>` and was refused with a list of every C header py2bin ships. A
header with a branch is read ahead of the translator by the C preprocessor, so
that the arm a C++ compiler takes is the one the translator is handed - and
that run could serve py2bin's C headers and not its C++ ones. It hands those
back to the translator now.

Three older things came out of reproducing it. A header that guards itself and
answers an object by value lost its `#ifndef` and kept its `#endif`: the head
of a function was found by walking back to the last `;` or `}`, which a
directive has neither of, so the guard was rebuilt away with the head - py2bin's
own `<string>` did this inside every guarded header that included it. The
pattern that reads a definition crossed a newline and could begin on the last
word of a `#define`; it reads a literal-blanked copy now, where a directive is a
literal. And a program's own `#ifdef __cplusplus` took the arm meant for C,
hoisting a `typedef int Tag;` above the class the other arm declared; the
translator answers that one name in its bare spellings, and the C run defines it
in the unit's own text and not inside py2bin's C headers.

2124 tests, 521 programs against clang++, 9 projects with
headers of their own, 3168 builds across six targets.

### 0.9.13 - the core of a platform SDK, written here; every kind of header, checked

py2bin refused a fetched platform header with words to the effect of "a
published copy is written for a compiler that is GCC or MSVC". Measured against
a real published set - mingw-w64, 1598 headers, with clang as the arbiter of
which are self-consistent - almost none of what stopped them was a compiler
extension. It was a word the header py2bin *replaced* would have defined
(`WINBOOL`, `__C89_NAMELESS`, `LCID`, `DECLARE_HANDLE`, `VOID`), or an ordinary
C construct py2bin refused (`typedef unsigned short wchar_t;`, a multi-character
constant, `#warning`). py2bin's own `<windows.h>` now defines the core's own
spellings, ships `<vadefs.h>` and `<winapifamily.h>`, reads `<_mingw.h>`, and
checks the layouts it writes against clang rather than reciting them. Of that
set, 331 headers parsed before and 565 do now. Two that parsed only because of
the removed `<wingdi.h>` pull (`dimm.h`, `usp10.h`, both wanting GDI types)
include it themselves now, as a program does.

Three things in that work were wrong on arrival and were put right before it
landed. A macro the program defined before one of py2bin's headers was kept
over py2bin's - so `#define EOF 0` and then `<stdio.h>` left EOF at 0, and a
`DECLARE_HANDLE` spelled before `<windows.h>` made `HKL` and `HFONT` four-byte
ints where the platform has pointers, silently. C says the last definition wins
and the compiler says so; that is what happens now. A pull of `<wingdi.h>`
guarded on `__has_include` fired for any directory holding that one file, and a
package brings it along without its neighbours often enough that a hello-world
stopped on a header nobody fetched; py2bin writes the two GDI shapes its own
headers lean on instead. And `extern int x = 5;` got its explanation back.

An anonymous `typedef struct { ... } counter;` - the way nearly every C header
names a type - was left below the classes, so a class holding a `counter` was
emitted first and named a type C had not reached. The tagged spelling had always
worked, which made it look like an include problem. It is hoisted with the rest.

Every way a header can reach the build is now a program the sweep runs: a
header in a subdirectory including a sibling relative to itself, a C header
wrapped in `extern "C"` with its implementation beside it, a header-only
template used from a `.cpp`, and the same header offered dead under `#if 0` and
then live - beside the projects, the fifty single-header programs, and the
tests that already covered quoted and angled lookup, `#pragma once` through
symlinks and two spellings of one file, a project's own `vector` beating
py2bin's, and fetched-against-shipped precedence. 2124 tests, 519
programs against clang++, 7 projects, 3156 builds across six
targets.

### 0.9.13 - three that built, ran, and answered wrongly

`printf("%.3f %.3f", x, y)` printed `1.750 0.000`. The floating formatter is
written out once and entered by a jump from every conversion after it, but the
slots inside its body were ordinary temporaries - reclaimed at the end of
whichever statement first formatted a float, then handed to a later statement
for its own arguments. Jumping in wrote over them, so the first conversion of a
printf destroyed the argument of the second. It took an earlier conversion to
show, because that is what shifts the offsets far enough for the collision to
land on an argument rather than on nothing; eleven of the thirteen lines of the
regression added with it were wrong.

A class holding another was never taken apart. C++ writes a destructor for a
class that does not declare one, whose whole job is to destroy the members, and
py2bin emitted none unless somebody wrote `~Box` by hand - so a member holding a
count, a buffer or a handle was simply never released. It is written now, and
deliberately not written where it cannot be got right: a shared base is
destroyed once by the complete object, and a subobject whose destructor is
inherited is reached by a call this translator writes against the wrong address.

A macro standing where a member declaration goes was read as part of the next
method's return type, so `#define FIELDS int a; int b;` gave the struct a
`sizeof` of 1 where C++ says 8, and a member whose type was a macro naming a
class never had its constructor run. The C++ stage reads what a file's own
`#define` lines say now, without running them, and answers only a name defined
once and never `#undef`ed. One defined inside an `#if` is refused rather than
resolved: which branch is taken is the preprocessor's answer, and taking it at
face value would have named a real class on a machine that never compiles that
branch - the one shape here that would have been silent.

And `extern int helper(int);` - the most ordinary declaration in C - was refused
unless the name was one of 197 py2bin had heard of, even with the definition of
`helper` in the same file. An `extern` on a function names the linkage it has
anyway; whether the symbol exists is a question three later mechanisms already
answer.

### 0.9.13 - what a conditional guarded, and a call on the implicit `this`

The C++ stage moves every preprocessing directive to the top of the file it
emits. For an `#include` that is right; for a conditional it was the one
outcome this project calls unacceptable. The `#if` and its `#endif` went up
while the lines they bracket stayed behind, so `#if 0` emitted an empty
conditional above the file and three live statements in the middle of it, and
both arms of an `#ifdef`/`#else` were compiled and both ran. A conditional is
taken whole now. One holding nothing but directives still goes up, brackets
and all - `#ifdef _WIN32` around an `#include` is how half the headers in the
world open, and hoisting the `#include` *out* of its guard would have been the
same mistake in the other direction.

A method returning an object by value returns nothing in the C: the caller
provides the space and the callee writes through a hidden pointer. The pass
that writes the temporary out keys on a receiver being *written*, and C++ lets
the receiver of a call on `this` go unwritten - so `name().c_str()` inside a
method came out as `A__name(this).c_str()`, which is not C, while
`this->name().c_str()` always worked.

The pass that writes a class's operators out took the parentheses off around a
bare name, and did not see the `if` in front of `if (p)` - so it wrote `if p`,
which is not C either. That is the commonest thing anyone writes with a
pointer, and it took `ComPtr` in `&lt;wrl.h&gt;` with it.

A header you supply now wins over the copy py2bin ships. The C preprocessor
always searched the given directories first; the C++ stage above it asked
py2bin's own tables first, so a project keeping its own `vector` was compiled
against py2bin's, silently. What stays py2bin's own is the includes written
*inside* its own headers, so overriding one does not take the rest apart.

Fifty corpus programs now each include one shipped header and use what it
declares, built for every target. That map is what found two headers that
compiled on five machines and not the sixth: `&lt;sys/types.h&gt;` spelled `ssize_t`
itself while the compiler settles it from the target's data model, and they
disagreed on Windows; `&lt;objidl.h&gt;` named two handles it never declared, so it
built on Windows and nowhere else.

And a fetch stopped at the first candidate that answered 404, because that is
an `HTTPError` and the loops caught only py2bin's own `FetchError`. Six loops
had it.

### 0.9.13 - four layouts that ran and answered wrongly

The worst kind of bug this compiler can have is one where the program builds,
runs, prints something, and is wrong — and all four of these were that.

A bitfield started a fresh storage unit whenever its *declared type* differed
from its neighbour's, where C asks only that a field not cross a boundary of
its own type. `unsigned char a : 3; unsigned int b : 5;` came out eight bytes
where it is four, and of sixty shapes checked against clang, fifty-three put
their fields in different bytes. `#pragma pack` never reached bitfields at
all. Every field still read back what was written to it, which is exactly why
this survived: only a struct that has to match something on a disk or a wire
would have noticed, and by then it is data that is wrong.

C++'s `bool` was written out as `int`, so `bool flag : 1;` — how every header
writes a flag — was a *signed* one-bit field holding 0 and -1, and a field set
to `true` compared unequal to `true`. `sizeof(bool)` was four.

`sizeof r` where `r` is a reference to a class answered how wide a pointer is,
because a reference is carried as one here. `memset(&r, 0, sizeof r)` cleared
eight bytes of an object of whatever size it really was.

`alignas(16)` on a member was neither implemented nor refused: read as an
ordinary declaration the member vanished from the struct, so a struct that
C++ says is 32 bytes had `sizeof` 1. It is refused by name now.

The rule these follow: a construct that changes what a program means or how
its memory is laid out is either implemented or refused by name. Building
something quietly different is the one outcome not worth having.

### 0.9.13 - a C or C++ program that needs a library is still one file

A program built against somebody else's component came out of `dist/` as two
files: the executable and the DLL the loader wants beside it. Two files is
one more than somebody can send, and the second one is the one that gets
left behind.

The library is folded into the program now. `py2bin cc --onefile` does it on
request, and the path that asks three questions does it whenever there is
anything to fold - SidecarBridge comes out as a single 220 KB `main.exe`
with `WebView2Loader.dll` inside it.

The launcher that stands in front of the program is read off the program:
where that is a desktop program, so is the launcher, because a console
launcher in front of a windowed program flashes a black rectangle on every
start and nobody passes a flag for a thing they did not know was happening.

### 0.9.13 - the program is run once, and what it opened is carried

Reading a program finds every branch without taking any of them. Running it
takes one branch and finds what only that branch knows: a directory whose
name is read out of a config file at run time is written down nowhere a
reader can follow. py2bin does the second and adds it to the first, without
being asked - a bundle missing a file it opens is a bundle that starts and
then cannot do the thing it was built for, and finding that out on somebody
else's machine costs more than a run here does. `--no-watch` turns it off
for a program that should not be started at build time.

Added, never instead. A run is one path through the program, so the error
page nothing failed to reach, the locale nobody selected and the template for
the route nobody visited are all opened by code that did not run. And in a
program with a window the pages are fetched by the engine behind it rather
than by Python, so watching never sees them at all - reading does.

It runs in a daemon thread with a time limit, so a program that never returns
- which is every program with a window - does not hold up the build: what it
opened before it settled is what gets carried. Only a Python program is run;
a C or C++ one is compiled and never started.

### 0.9.13 - which project publishes a module is asked, not remembered

**A library's own files come with it, whatever they are.** py2bin knew 41
import names whose project is spelled differently - `PIL` is `pillow`, `yaml`
is `PyYAML` - and a module outside that list was reported as one it could not
name a project for, so the build went on without it. `certifi` was outside
it, which meant a program calling `certifi.where()` was bundled without
`cacert.pem` and failed the first time it opened a connection.

An installed package records the import names it provides, so the machine
doing the build already knows. That is asked first now, and the list is what
is left for a package that is *not* installed here - a cross build for a
machine this is not, where there is no metadata to read.

Nothing filters a package by file type. `certifi`'s `.pem`, a library's
`.csv`, `.json`, `.dat` or `.html` all travel with it, because what is
carried is the package and not a selection from it.

### 0.9.13 - assets are found by reading the program, not by knowing a layout

**What a program opens is read out of the program.** py2bin used to look for
six directory names beside the entry - `web`, `assets`, `static`,
`templates`, `resources`, `data` - which is six of the names an author might
pick and not the one they did. `ui`, `frontend`, `gui`, `pages`, `site`, an
`index.html` lying loose with no directory at all: none of them were carried,
and the bundle started and could not draw anything.

There is no list now, and no depth. A program says where its files are, and
what it says is worked out without running it:

```python
webview.create_window("App", "ui/index.html")                  # outright
os.path.join(os.path.dirname(__file__), "pages", "index.html")  # in pieces
ROOT = Path(__file__).parent.parent                             # through a
STYLE = ROOT / "assets" / "app.css"                             # constant
```

All three are followed, along with the modules the program imports from
beside it. That is what reaches a directory the program does not sit next to
- `../shared/web` and `parents[2] / "elsewhere"` are as findable as `web`,
because the program said so either way.

What a path assembled at run time cannot be read, so what is beside the
program is carried as well - judged by what is in it, not by what it is
called. A directory of nothing but source is the program and is already
handled; a directory with anything else in it is data and travels whole,
however deep it goes. Version control, caches, virtual environments and the
output directory are passed over, and py2bin says which, because something
not carried is worth seeing rather than guessing at.

### 0.9.13 - the allocator was 32-bit on Windows

**Every `malloc` on a Windows target handed back a truncated address.** The
arena's bump pointer was held in an `unsigned long`, which is eight bytes on
every platform py2bin targets except the one it matters on: Windows is LLP64,
where a `long` is four bytes and a pointer is eight. The kernel maps the arena
wherever it likes and on a 64-bit process that is usually above the four
gigabytes that fit, so the top half of the address was cut off and every
block handed out was a low address belonging to nobody.

Nothing said so. A program that never allocates was unaffected, which is most
of the corpus; one that did either faulted or quietly wrote somewhere else.
It was found by a real program on a real machine: SidecarBridge got as far as
its own error dialog, reporting `E_POINTER` from a WebView2 call it had handed
an object that `new` had just failed to make.

`size_t` now, which is the width of a pointer on every target - which is the
property being relied on, so it is the one named. A corpus program checks
that an address above four gigabytes survives the allocator intact, and a
test reads the header to make sure no address goes back into a `long`.

**And then the first `malloc` on Windows still answered nothing.** The same
program, the same dialog, the same `E_POINTER` - after the address width was
fixed. The cause was next to it and had been there all along.

The Microsoft x64 ABI gives a callee 32 bytes above the return address to
spill its four register arguments into, and makes the *caller* reserve them.
py2bin's module body does. A *function* body does not: the frame a function
gets is `_frame_bytes(slots, 0)`, which is exactly its locals and nothing
else, so a call that does not reserve the space itself lets the callee write
over that function's own first four slots.

`HeapInit` - the one-time `VirtualAlloc` that reserves the arena - was such a
call, and it runs inside `malloc`:

```c
void *malloc(size_t __n) {
    if (__py2bin_heap_end == 0) {
        __py2bin_heap_bump = (size_t)__py2bin_arena();  /* clobbers __n */
    }
    __n = (__n + 15) & ~15;
    if (__n > __py2bin_heap_end - __py2bin_heap_bump) return NULL;
```

`__n` is slot zero. So the first `malloc` in every Windows program compared a
size it no longer held against the arena and answered NULL - and only the
first, because the reservation happens once. Everything after it was correct,
which is exactly what made it invisible: the window opened, the program ran,
and the single allocation that failed was whichever one happened to come
first. In SidecarBridge that was the WebView2 callback, so the loader was
handed a null handler and said `E_POINTER` - and the program blamed a missing
runtime, on a machine where the runtime was installed and answering.

Four other call sites had the same gap - `Write`'s `GetStdHandle` and
`WriteFile`, and both `ExitProcess` paths. All nine Windows call sites reserve
it now: 32 bytes, or 48 where the call takes a fifth argument and writes a
count back above the shadow area. Three tests read the emitted `.text` and
fail if any `call [rip + disp32]` in it has no reservation in front of it.

Twice now a Windows-only mistake in this file has been found by running a real
program on a real machine rather than by anything here. Both were invisible to
2,000 tests and 300 corpus programs for the same reason: they are properties
of an ABI that only one target has, and nothing on this side of the build
executes that target's code.

### 0.9.13 - a Windows WebView2 program, from C++, with no toolchain

SidecarBridge - three C++ files, a fetched WebView2 header and a vendor DLL -
builds to a 627 KB PE32+ for windows-x86_64 with py2bin alone. What it needed
along the way is listed under [C++, translated to C](#c-translated-to-c):
`Callback<I>(lambda)` written out as the class it is - carrying the enclosing
object or carrying nothing, `[]` being as ordinary as `[this]` and having been
refused until a diagnostic needed one - `--library` for a DLL
somebody else shipped, `wWinMain` and the desktop subsystem, `swprintf`, and
the ordinary C++ a corpus program never happens to write - `operator&` on a
holder, a method called on a pointer parameter, `operator=` chosen by what is
being assigned, a destructor that must not run at a `return` above the
declaration it belongs to.

Three of those were silent rather than loud, which is the kind worth naming.
A `{` inside a string literal opened a block that never closed, so the rest of
the statement was lifted out and put back with whatever had been written into
it in the meantime - inside the string. A reference to a class is a pointer
here, which made `r[i]` on one read as an element of an array rather than as
the class's own subscript. And `path a = base() / "web";` read the call as the
whole initialiser and dropped the operator, so the program compiled and
quietly did half of what it says.

### 0.9.13 - what a real Intel Mac refuses

Two bugs, both fatal, both invisible on Apple silicon and invisible under
Rosetta. **If you build anything for macOS, upgrade.**

*Every `compile-capi` x86-64 binary segfaulted before printing anything.*
System V wants `rsp` 16-byte aligned at the call instruction. An image the
kernel starts is already aligned; one entered through `LC_MAIN` is not,
because dyld *calls* it and the return address is already on the stack. The
entry frame was a multiple of 16, which preserved that 8 and handed every call
out of the entry a stack misaligned by exactly it - and the first `movaps` to a
stack slot in the callee raises a general-protection fault. CPython's start-up
does one, so the crash was inside `_PyRuntimeState_Init`. Only the entry was
ever wrong: an internal function pushes `rbp` first, and that push corrects the
8.

*Every macOS freeze bundle carried a mis-signed interpreter.* The framework is
signed as a *bundle* - its code directory hashes an `Info.plist` and a
`_CodeSignature` that a freeze bundle does not carry - and the standard library
beside it is pruned. What shipped was a signature describing something that was
not there, and `codesign` had been saying so for months: "invalid Info.plist".
Apple silicon loads it anyway. Rosetta loads it anyway. A real Intel Mac
refuses the dylib outright, so the program dies before a line of it runs,
naming a library sitting exactly where the bundle put it. The bytes were never
corrupt - the shipped framework is byte-identical to python.org's. It was the
claim attached to it that had stopped being true. Anything this alters is now
signed again over what it actually is.

This was not specific to Intel, or to universal builds. The signature has been
wrong in every macOS freeze bundle since the pruning was added; arm64 simply
never refused one.

### 0.9.12 - all six targets have now been run

No change to the compiler. This records a verification result that 0.9.11 was
published too early to carry.

py2bin has six targets, and until 0.9.11 two of them - both Windows - had only
ever been *read*: parsed, checked against the format, disassembled, never
started, because there is no Windows machine here. 0.9.11 fixed the four bugs
that came out the first time somebody started one. Windows arm64 was still
untried when it went out, and has since passed on a Windows 11 ARM64 virtual
machine, which runs ARM64 instructions on an ARM64 processor - the code is
executed, not translated.

So every target has now had its output compared against CPython's on a machine
that actually ran it: darwin-arm64 natively, both Linux targets in containers,
and darwin-x86_64 and both Windows targets on the author's hardware.

Worth saying plainly, because it is the whole lesson of 0.9.11: reading a
generated image tells you it is well formed, and tells you nothing about
whether it runs. Four bugs lived in that gap, every one of them fatal to every
Windows binary py2bin produced, and not one of them in the compiled code.

### 0.9.11 - the Windows binaries had never been started on Windows

Every release before this one was found by compiling a program and comparing
its output against CPython, on macOS and Linux. The Windows images had only
ever been *read* - parsed, checked against the format, disassembled - and
never started, because there is no Windows machine here.

Then somebody started one. Four bugs, over four runs on real hardware. Every
one was fatal to every Windows program the compiler produced, and not one
could have been caught by comparing output, because in all four the program
never reached a `print`. They are worth reading as a set: they are all the
same kind of mistake, and none of them is in the compiled code.

*Every native-tier `.exe` was unloadable.* The import table's own addresses -
the DLL name, the lookup table, the address table - were computed against a
data section fixed at `0x2000`, which was correct only while the code fitted in
one page. Real programs are forty times that, so the section moved and those
addresses pointed into the middle of the code. Windows read machine code as a
DLL name and refused the image. A sibling bug, the two sections overlapping,
had been found and fixed earlier; the addresses *inside* the table were left
pointing at the old place. Both architectures, every program.

*A frozen `.exe` threw away everything it printed.* The launcher started the
real program with `bInheritHandles` false and `CREATE_NO_WINDOW` set, so the
child inherited none of the launcher's standard handles and got no console
either. It failed on its first `print`, and the traceback went to the same
missing handle. From outside: a silent exit 1 with two empty files.

Both are now checked by reading the generated image the way the loader reads
it - resolving every import RVA and asserting it lands in the data section, on
a program deliberately larger than one page.

**Then the second run found the third.** With the native tier passing, the
frozen executable still exited 1 with nothing to say. Its launcher is a copy
of `python.exe`, and Windows resolves an executable's imported DLLs from the
directory that executable is in - but the launcher was moved to the bundle
root while the runtime pack kept its own `runtime/` directory, leaving
`pythonXY.dll` one level down. `CreateProcess` fails outright in that case,
before any of the program's code runs.

It had always worked when built *on* Windows, because there the runtime is
staged at the bundle root and "root" and "beside the interpreter" are the same
directory. Cross-built they are not. The launcher now goes beside the
interpreter wherever that is; a bundle built on Windows is unchanged.

The one-file launcher also said nothing when it failed, which is why this took
a second run to see: its PowerShell stage wrote errors to the error stream,
and PowerShell serialises that stream as CLIXML when it is redirected, so a
failure arrived as a page of XML containing only a progress record. Errors are
now written to stdout as a sentence.

**And the third run found the same bug a third time.** With the layout fixed
the frozen program ran and exited 0 - printing nothing. Its PowerShell stage
started the program with `CreateNoWindow`, which is the mistake the launcher
stub made one level up: a console program denied a console has nowhere to
write. The program was correct every time; its output was being thrown away.
It is set now only for a windowed build, where suppressing a console is the
point.

Three failures, one shape. A child process is not given its parent's console
by default - not by `CreateProcess`, and not by the .NET wrapper over it - and
a program that cannot write looks exactly like a program with nothing to say.

**The fourth run passed.** All three tiers, on a physical x86-64 Windows
machine: the native `.exe`, the frozen `.exe` carrying its own CPython, and
the C-API `.exe` driving a CPython 3.14 it downloaded itself. Linux passes the
same way, and so does Windows arm64 on an ARM64 virtual machine - the target
that had never once been started until this release.

So all six targets have now been *run*, not merely built and inspected. What
is worth keeping is that the compiled programs were right on every one of
those runs: all four bugs were in where the executable was put and what its
children were allowed to write to. Reading a generated image tells you it is
well formed. It does not tell you it runs.

### 0.9.1 - 0.9.10

Ten releases in one sitting, all of them found by compiling a shape and
comparing what came out against the interpreter. Roughly five hundred shapes
went through, and the pattern was that bugs came from *new kinds* of test
rather than more of the same kind - eighteen sweeps of output comparison went
quiet, and then packaging, a wheel-install test, leak measurement and an
adversarial sweep each found something on their first run.

**A program is more than a flat directory of files.** Only a `.py` beside the
entry was compiled in, so `import pkg` failed at start-up. Now: packages and
submodules, relative imports resolved at compile time, PEP 420 namespace
directories, `importlib.import_module("pkg.thing")` where the name is written
down, and everything under `src/` reached the way programs reach it.

**Three things that write on a function.** `abc.abstractmethod` sets one
attribute, `functools.wraps` sets six, and an annotated `def` writes
`__annotations__`. A compiled function has no `__dict__`, so all three failed
- and between them they are how a great many programs begin, how nearly every
decorator is written, and how most modern Python is typed. Each is now handed
an object that can hold what it writes. With them came `f.__doc__`,
`inspect.signature` showing the annotations, and `singledispatch`.

**The ends of a generator's life.** `next` on an exhausted generator stopped
answering at all; `close` on a fresh one complained; a delegating generator
did not close what it delegated to, so a cancelled `asyncio` task ran no
cleanup. `athrow` did not exist.

**Which exception is being handled belongs to the call, not the thread.** A
`finally` now runs with the exception it interrupted on record, so what it
raises is chained to it; and a body whose handler raised no longer leaves its
exception on record for the caller.

**A `try` in a loop leaked.** A handler holds two references and released them
only when the clause fell off its end, so `except E: raise F(...)` leaked 160
bytes a turn. Found by measuring memory across two identical runs, which is a
thing output comparison cannot see.

**`dir()` and comprehension capture stopped being refusals.** `dir()` is
`sorted(locals())`, which the compiler already builds. And a closure made in a
comprehension now shares the comprehension's variable, as Python does - the
cell is named after the comprehension, so a variable of the same name outside
is never involved.

**Smaller, and each a wrong answer rather than a missing one:** `__spec__` fell
through to the builtins module and answered `"builtins"`; `globals()` outside
the entry module read the entry's; two closures that captured nothing were the
same closure, so a set of them kept one; a source file was always read as
UTF-8, so a Latin-1 file was refused; and the same source compiled twice gave
two different binaries, because a temporary was named after an object's
address.

**`freeze` did not work at all on Homebrew's Python** - the bundle carried a
`bin/python3` that hands over to a file the bundle did not have. It built
cleanly and died at start-up. It survived every earlier test because the
`python3` on the machine that built them is python.org's.

**Windows ARM64 wrote one word where two were reserved**, leaving an invalid
instruction in the middle of the code that any large enough program would
reach.

### 0.9.0 - what a compiled function could not do

Metaclasses, `enum` and `dataclasses`, generator and `async def` methods,
async generators and comprehensions, `locals()`, a real `globals()`, `eval`
and `exec`, and `sys.exc_info()` inside an `except`. Two silent wrong answers
went with them: a default argument was evaluated on every call rather than
once at the `def`, so `def f(x=[])` did not share its list; and a closure could
reach a module-level function where a parameter of the same name shadowed it.

### 0.8.9 - verdicts, borrowed references, and a leak in every `try`

Fourteen of twenty-seven measured rows moved to 0.80× or better. `except`
clauses leaked their exception class per turn; borrowed references were
returned where owned ones were expected; a `with` whose `__exit__` returned a
value did not suppress.

### 0.8.5 - 0.8.8

`0.8.8` refused what an archive may not contain - a member escaping its
directory, a symlink pointing out of it - and pinned the same rule in the
bootstrapper. `0.8.7` fixed long functions overflowing a frame and names read
before binding. `0.8.6` repaired 0.8.5 and added the six-target matrix.
`0.8.5` was the first correctness sweep: wrong answers on integer overflow,
`-0.0`, evaluation order, and `__len__` called twice.

## Where else this is written down

The PyPI page carries the same grid, the same account of how the pieces fit,
and the install instructions on their own:
**https://pypi.org/project/python-to-binary/**. It is generated from
`README-pypi.md` in this repository, so the two cannot drift without the
drift being visible in a diff.

## Development

```sh
git clone https://github.com/yu314-coder/python_to_binary.git
cd python_to_binary
python3 build.py
```

The repository is the tool: `src/`, `build.py`, the examples and what
documents them. The test suite, the corpora and the benchmark cases live with
the development tree and are run there before every release. Two of the tests compile a program in a *fresh interpreter* and
assert that `ctypes`, `_ctypes` and `subprocess` are absent from `sys.modules`
afterwards - one through the Python path, one through the C++ one. "No
toolchain" is not a promise here; it is a thing the suite checks. The suite fails if any module under `src/` imports
`subprocess`, `multiprocessing`, `pty`, `distutils` or `setuptools`, or names
an external toolchain as a value - which is what keeps the zero-toolchain
claim honest rather than aspirational.

[^corpus]: Freshly measured, on this machine, at the commit that carries this
    line: each of the 889 programs compiled with `compile-capi` for the host
    and run, and its stdout and exit code compared against CPython's. The
    harness is scratch rather than committed, which is why the method is
    written out here rather than pointed at. Comparing stderr as well - which
    means comparing tracebacks a compiled program cannot produce - the figure
    is 804; see *It behaves as CPython does* for what the other 82 are. What
    is checked on every change is the 2005-test suite.
