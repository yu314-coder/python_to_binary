#!/usr/bin/env python3
"""Build a program with the py2bin sitting next to this file.

    python3 build.py [path/to/your/program]

Nothing is installed and nothing is downloaded to get started: this runs the
`src/py2bin` in the clone it lives in. Answer three questions - which file,
which machine, and which of the two ways to build it: ship Python with it the
way PyInstaller does, or compile it to machine code. Everything else is found
or downloaded rather than typed.

The questions themselves live in `py2bin.interactive`, so `py2bin make` asks
exactly the same ones for anyone who installed with pip. This file is the way
in when there is no install, only a clone.

`get-py2bin.py` is the other half: it fetches py2bin when there is no clone
either.

One thing this file has to handle that it did not ask for: it is called
`build.py`, and `build` is also the name of the standard PEP 517 frontend that
packages a project. `python -m build` from this directory puts the working
directory first on the path and finds *this* file, so a command meant to write
a wheel instead started asking which machine to compile for - and, given an
argument like `--outdir`, went looking for a program of that name. That is not
a mistake anyone would think to make twice, but they would make it once, and
the failure did not say what had happened. :func:`_shadowed_the_packaging_tool`
notices and hands over.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "src"


def _shadowed_the_packaging_tool() -> bool:
    """True when `python -m build` reached this file instead of the frontend.

    `__spec__` is what tells them apart: running a file as a script leaves it
    None, and `-m` sets it to the module name that was asked for. Nobody types
    `python -m build` wanting the three questions, so the intent is not in
    doubt.
    """

    return __spec__ is not None and __spec__.name in ("build", "build.__main__")


def _hand_over_to_the_packaging_tool() -> int:
    """Run the real `build`, found by looking past this directory."""

    import runpy

    # This directory is what shadowed it, so take it out and let the ordinary
    # import machinery find the installed package. Both spellings go: `-m`
    # inserts the working directory as an absolute path, and a plain empty
    # string means the same thing.
    sys.path = [
        entry
        for entry in sys.path
        if entry not in ("", ".") and Path(entry).resolve() != HERE
    ]
    sys.modules.pop("build", None)
    try:
        runpy.run_module("build", run_name="__main__", alter_sys=True)
    except ImportError:
        print(
            "`python -m build` found this repository's build.py rather than "
            "the packaging frontend of the same name, and no installed "
            "`build` was there to hand over to.",
            file=sys.stderr,
        )
        print(
            "Install it with `pip install build`, or use `uv build`, which "
            "does not go through a module name this file can shadow.",
            file=sys.stderr,
        )
        print(
            "To reach this file on purpose - the three questions that compile "
            "a program - run `python3 build.py`.",
            file=sys.stderr,
        )
        return 1
    return 0


def main() -> int:
    if not (SOURCE / "py2bin" / "__init__.py").is_file():
        # Said on stdout: some editors show only that, and an explanation
        # nobody sees is the same as no explanation.
        print(f"No py2bin beside this script - expected {SOURCE / 'py2bin'}.")
        print("Run this from a clone of the repository, or use get-py2bin.py.")
        return 1
    sys.path.insert(0, str(SOURCE))
    from py2bin.interactive import main as ask

    answers = _read_arguments(sys.argv[1:])
    if answers is None:
        return 2
    return ask(**answers)


#: Every question this can answer in advance, and what it answers with when
#: nothing is said. The names are `py2bin.interactive.main`'s own parameters,
#: so an answer added there is added here by writing it down once.
_ANSWERS = {
    "where": None,
    "target": None,
    "method": None,
    "include_dirs": (),
    "auto_fetch": False,
    "defines": (),
    "libraries": (),
    "watch": True,
    "onefile": True,
    "publisher": None,
    "product": None,
    "description": None,
    "app_version": None,
    "copyright": None,
    "keep_modules": (),
}

#: The options that take a value, and which answer each fills in. Repeatable
#: ones collect; the rest replace.
_TAKES_A_VALUE = {
    "--target": ("target", False),
    "--how": ("method", False),
    "--include": ("include_dirs", True),
    "-I": ("include_dirs", True),
    "--define": ("defines", True),
    "-D": ("defines", True),
    "--library": ("libraries", True),
    "-l": ("libraries", True),
    "--keep-module": ("keep_modules", True),
    "--publisher": ("publisher", False),
    "--product": ("product", False),
    "--description": ("description", False),
    "--app-version": ("app_version", False),
    "--copyright": ("copyright", False),
}

#: The options that are a yes or a no on their own.
_SWITCHES = {
    "--auto-fetch": ("auto_fetch", True),
    "--watch": ("watch", True),
    "--no-watch": ("watch", False),
    "--onefile": ("onefile", True),
    "--no-onefile": ("onefile", False),
}

#: What each is for, in the order `--help` should list them, under the
#: heading it belongs to. `--help` is written from this and from nothing
#: else, so an option cannot be taken and left unexplained.
_EXPLAINED = (
    (
        "Any program",
        (
            ("--target NAME", "which machine, without being asked: linux-x86_64,"),
            ("", "linux-arm64, darwin-x86_64, darwin-arm64, darwin-universal2,"),
            ("", "windows-x86_64 or windows-arm64"),
            ("--auto-fetch", "download what this cannot find here: a runtime, a"),
            ("", "package, a header, a library"),
            ("--no-onefile", "leave what is carried beside the program, not in it"),
            ("--onefile", "fold it in (what happens anyway)"),
        ),
    ),
    (
        "A Python program (.py)",
        (
            ("--how NAME", "freeze (ship Python with it), compile-capi (machine"),
            ("", "code that drives the interpreter) or compile (machine code"),
            ("", "alone, for the subset that needs no interpreter)"),
            ("--no-watch", "do not run the program once to see what it opens"),
            ("--watch", "run it (what happens anyway)"),
            ("--keep-module NAME", "carry this module though nothing imports it"),
            ("", "by a name that is written out - a plugin picked from a"),
            ("", "setting, a driver named in a URL (repeatable)"),
        ),
    ),
    (
        "A C or C++ program (.c .cpp .cc .cxx)",
        (
            ("--include DIR, -I", "where to look for headers (repeatable). The"),
            ("", "program's own folder and include/, inc/, headers/, src/"),
            ("", "beside it are looked in without being named"),
            ("--define NAME, -D", "define a macro before the file is read: NAME or"),
            ("", "NAME=VALUE (repeatable)"),
            ("--library NAME, -l", "a DLL a called function lives in, the way a build"),
            ("", "with a linker is given an import library (repeatable)"),
            ("--auto-fetch", "also downloads a header that is not here, and finds"),
            ("", "which library an undefined function is exported from"),
        ),
    ),
    (
        "What the program says of itself (Windows, and a macOS .app)",
        (
            ("--publisher NAME", "the company: Company in Explorer, Publisher in Task"),
            ("", "Manager's start-up list"),
            ("--product NAME", "the product's name (default: the program's)"),
            ("--description TEXT", "what Task Manager calls the running process"),
            ("", "(default: the program's name)"),
            ("--app-version N.N.N.N", "file and product version (default: 1.0.0.0)"),
            ("--copyright TEXT", "the copyright line (default: none)"),
            ("", "On a Mac the version, copyright, description and product"),
            ("", "go in the .app's Info.plist; a publisher has no place there"),
        ),
    ),
)

#: What `--help` says after the options: the things that are true of a build
#: and that no option's one line has room for.
_HOW_IT_GOES = """\
How a C or C++ program is built

  There is no linker. Every .c/.cpp/.cc/.cxx beside the one you name is
  part of the program and is compiled with it as one unit; a file that
  defines a main of its own is taken to be another program and left out.
  A name two files each keep to themselves with `static` stays two names.

  C++ is translated to C and then compiled by the same compiler - classes,
  templates, lambdas, exceptions, the containers, strings and streams of
  the standard library. A construct that is not translated yet is refused
  by name, with the file and line, rather than compiled into something
  else. Headers are py2bin's own: the system's are never read, so the
  result does not depend on what this machine has installed.

  What the sources name is carried. A file or folder a string in the
  program names, found beside the source or one level up, travels with
  the program; with --onefile (the default) it is folded into the one
  executable, and a DLL named with --library is folded in with it.

What the program says of itself

  These are strings in the file's version resource. A C or C++ program
  has no version resource unless one of them is given. When what the
  program carries is folded into one file, that file says them too.
  They are not a signature: Windows names the publisher of a downloaded
  program from its certificate, and calls an unsigned one unknown
  whatever is written here.

  A Python program built for a Mac comes out as a .app, and its
  Info.plist says the version (three numbers), the copyright line, the
  description and the product name - what Finder's Get Info and the
  About box show. It has no key for a company: a Mac reads that from a
  signing certificate. For anything else - a Linux program, a bare
  executable on a Mac - they are left out, and the build says so.

Examples

  python3 build.py                         ask everything
  python3 build.py app.py --target windows-x86_64 --how freeze
  python3 build.py app.py --how compile-capi --no-watch
  python3 build.py src/main.cpp --target windows-x86_64 --auto-fetch \\
      --library WebView2Loader.dll --define NDEBUG -I third_party
  python3 build.py app.cpp --target windows-arm64 --no-onefile
  python3 build.py app.py --target windows-x86_64 \\
      --publisher "Example Studio" --product "Example" \\
      --description "Example editor" --app-version 2.1.0 \\
      --copyright "(c) 2026 Example Studio"

`py2bin make` asks the same questions for an installed py2bin, and
`py2bin freeze`, `compile-capi` and `cc` are the commands underneath, each
with a --help of its own.
"""


def _read_arguments(given: "list[str]") -> "dict | None":
    """The path, and any of the questions answered in advance. None if unread.

        python3 build.py app.py
        python3 build.py app.cpp --target windows-arm64
        python3 build.py app.cpp --auto-fetch
        python3 build.py app.c --define NDEBUG -D VERSION=3
        python3 build.py app.cpp --library WebView2Loader.dll
        python3 build.py app.py --no-watch --no-onefile
        python3 build.py app.py --target windows-x86_64 --publisher "Example Studio"

    Answering them here is what lets a script use this same entry point
    rather than a different one - a build that is only reachable by typing at
    it is a build nothing can check.

    Read into a dict rather than a tuple in a fixed order. The tuple grew a
    field every time this learned another answer, and every caller and every
    early return had to grow with it in the same order; one of them did not,
    and the mistake was silent until something ran.
    """

    answers = dict(_ANSWERS)
    collected: "dict[str, list[str]]" = {}
    index = 0
    while index < len(given):
        piece = given[index]
        if piece in _TAKES_A_VALUE:
            if index + 1 >= len(given):
                print(f"{piece} needs a value after it.")
                return None
            key, repeats = _TAKES_A_VALUE[piece]
            if repeats:
                collected.setdefault(key, []).append(given[index + 1])
            else:
                answers[key] = given[index + 1]
            index += 2
            continue
        if piece in _SWITCHES:
            key, value = _SWITCHES[piece]
            answers[key] = value
            index += 1
            continue
        if piece in ("-h", "--help"):
            print(__doc__.strip().split("\n\n")[0])
            print()
            print("    python3 build.py [path/to/program-or-folder] [options]")
            for heading, options in _EXPLAINED:
                print(f"\n{heading}\n")
                for spelled, why in options:
                    print(f"  {spelled:22s} {why}")
            print()
            print(_HOW_IT_GOES, end="")
            return None
        if piece.startswith("-"):
            print(f"{piece} is not an option this understands.")
            return None
        answers["where"] = piece
        index += 1
    for key, values in collected.items():
        answers[key] = tuple(values)
    return answers


if __name__ == "__main__":
    if _shadowed_the_packaging_tool():
        raise SystemExit(_hand_over_to_the_packaging_tool())
    raise SystemExit(main())
