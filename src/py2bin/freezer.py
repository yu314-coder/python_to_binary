from __future__ import annotations

import json
import hashlib
import os
import plistlib
import re
import shutil
import struct
import stat
import sys
import sysconfig
import tempfile
import zipfile
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import default as email_policy
from pathlib import Path, PurePosixPath

from .analyzer import analyze
from .builder import _copy_distribution, _copy_project
from .icons import install_macos_icon, macos_info_plist
from .native.compiler import host_target
from .native.launcher import macos_shell_launcher
from .native.compiler import UNIVERSAL_SLICES, UNIVERSAL_TARGET
from .onefile import create_onefile
from .runtime_packs import (
    RuntimePackInfo,
    install_runtime_pack,
    inspect_runtime_pack,
    write_runtime_manifest,
)
from .windows_icon import Identity, install_windows_icon, install_windows_identity

# CPython version fetched for a cross-target bundle when none is requested.
# It is pinned rather than "latest" so an unattended build is reproducible.
_DEFAULT_FETCH_PYTHON = "3.12.9"


@dataclass(frozen=True, slots=True)
class FreezeResult:
    bundle: Path
    launcher: Path
    files: int
    bytes: int
    distributions: tuple[str, ...]
    target: str
    python: str
    onefile: bool


@dataclass(frozen=True, slots=True)
class RuntimePackResult:
    pack: Path
    files: int
    bytes: int
    target: str
    python: str


@dataclass(frozen=True, slots=True)
class WheelInfo:
    path: Path
    name: str
    top_levels: tuple[str, ...]
    requirements: tuple[str, ...]
    python_tag: str
    abi_tag: str
    platform_tag: str


_REQUIREMENT_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_WEB_ASSET_KINDS = {
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".wasm": "webassembly",
}


#: Parts of a CPython installation that exist to *build* things, to test
#: itself, or to document itself. A compiled application runs none of them, and
#: together they are the difference between a bundle that is four times the
#: size of what other compilers produce and one that is comparable.
_UNUSED_AT_RUNTIME = (
    "site-packages",     # the application's own, added separately
    "config-*",          # libpython.a and friends: for building extensions
    "ensurepip",         # installing pip into a venv
    "pydoc_data",        # topic text for the help() browser
    "idlelib",           # the bundled editor
    "turtledemo",
    "test",
    "tests",
    "lib2to3",
    "__pycache__",
    "*.pyc",
    "*.pyo",
    "*.a",               # static libraries
    "*.exe",
)

#: The ones that describe the *installation's* layout and mean nothing inside
#: somebody's package. `config-*` is `lib/python3.12/config-3.12-darwin`, a
#: directory; matched against a package's files it also took OpenCV's
#: `cv2/config-3.py`, which the package reads at import and cannot start
#: without.
_ONLY_OF_THE_INSTALLATION = ("config-*", "site-packages")


def _baggage(names_a_directory_only: bool):
    """What a copy leaves behind, as `shutil.copytree` asks for it.

    For the standard library the installation's own names apply, and only to
    directories - which is what they are. For a package they do not apply.
    """

    import fnmatch

    def ignored(directory: str, names: list[str]) -> set[str]:
        skipped: set[str] = set()
        for name in names:
            for pattern in _UNUSED_AT_RUNTIME:
                if not fnmatch.fnmatch(name, pattern):
                    continue
                if pattern in _ONLY_OF_THE_INSTALLATION and not (
                    names_a_directory_only
                    and (Path(directory) / name).is_dir()
                ):
                    continue
                skipped.add(name)
                break
        return skipped

    return ignored


def bundle_site_packages(bundle: Path, sources: tuple[Path, ...]) -> None:
    """Copy the application's packages into a macOS bundle, without baggage."""

    copy_site_packages(
        bundle / "Contents" / "Resources" / "site-packages", sources
    )


def copy_site_packages(destination: Path, sources: tuple[Path, ...]) -> None:
    """Copy the application's packages to `destination`, without their baggage.

    A site-packages directory carries the test suites, the build metadata and
    pip itself. None of it runs; together, for one small application, it was
    29 MB of 66.

    Shared by every layout rather than written twice: a target with no bundle
    puts its packages beside the executable instead, and carrying the baggage
    there and not in a `.app` would be an accident of which branch ran.
    """

    import shutil

    destination.mkdir(parents=True, exist_ok=True)
    for source in sources:
        for item in source.iterdir():
            if any(
                item.match(pattern)
                for pattern in (*_UNUSED_AT_RUNTIME, "pip", "*Test", "*.dist-info")
                if pattern not in _ONLY_OF_THE_INSTALLATION
            ):
                continue
            target = destination / item.name
            if item.is_dir():
                shutil.copytree(
                    item,
                    target,
                    dirs_exist_ok=True,
                    ignore=_baggage(False),
                    symlinks=True,
                )
            else:
                shutil.copy2(item, target)


#: Packages the import machinery reaches by *name* rather than by an import
#: statement, so no amount of reading the source finds them. `encodings` is the
#: clearest case: a codec is looked up by its name at run time, and a bundle
#: without it cannot even open a text file.
_REACHED_BY_NAME = (
    "encodings",
    "codecs",
    "importlib",
    "site",
    "sitecustomize",
    "abc",
    "io",
    "os",
    "posixpath",
    "genericpath",
    "stat",
    "_collections_abc",
    "warnings",
    "types",
    "enum",
    "re",
    "sre_compile",
    "sre_parse",
    "sre_constants",
    "functools",
    "operator",
    "collections",
    "keyword",
    "heapq",
    "itertools",
    "reprlib",
    "copyreg",
    "traceback",
    "linecache",
    "tokenize",
    "token",
    "zipimport",
    "runpy",
    "threading",
    "weakref",
    "contextlib",
)


#: Extensions the interpreter itself reaches during start-up or through
#: machinery no import statement mentions. Keeping these is cheap; finding out
#: the hard way that one was needed is not.
_INTERPRETER_NEEDS = frozenset(
    {
        "codecs", "io", "abc", "collections", "functools", "locale",
        "opcode", "operator", "signal", "sre", "stat", "struct", "thread",
        "weakref", "posixsubprocess", "socket", "select", "math", "errno",
        "time", "datetime", "random", "hashlib", "ssl", "zlib", "bz2",
        "lzma", "asyncio", "queue", "heapq", "bisect", "json", "pickle",
        "csv", "decimal", "uuid", "contextvars", "typing", "zoneinfo",
        "statistics", "multiprocessing", "scproxy", "unicodedata",
        "elementtree", "pyexpat", "binascii", "fcntl", "termios", "grp",
        "pwd", "sha2", "sha3", "blake2", "md5", "sha1", "hmac", "posixshmem",
    }
)


def _module_imports(source: str) -> set[str]:
    """Every module name this source imports, dotted names included.

    An `import` statement, and the two ways of importing by a string that
    Python itself provides when the string is written out:
    `importlib.import_module("json")` and `__import__("json")`. The module is
    followed through whatever name the source gave it - `import importlib as
    il`, `from importlib import import_module as load`. A name with only its
    front written out, `import_module("plugins." + chosen)`, says which
    package is meant if not which module, and a package is kept whole.

    A name that is a variable through and through cannot be read from the
    source at all; `prune_unreachable` takes those from its caller.
    """

    import ast

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    found: set[str] = set()
    # Names this source can call to import by a string.
    importlib_names: set[str] = set()
    importers: set[str] = {"__import__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
            for alias in node.names:
                if alias.name == "importlib":
                    importlib_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
            found.update(f"{node.module}.{a.name}" for a in node.names)
            if node.module == "importlib":
                for alias in node.names:
                    if alias.name == "import_module":
                        importers.add(alias.asname or alias.name)

    def written_out(argument) -> "str | None":
        """The module a call's first argument names, as far as it is written."""

        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            return argument.value
        front = None
        if isinstance(argument, ast.BinOp) and isinstance(argument.op, ast.Add):
            front = argument.left
        elif isinstance(argument, ast.JoinedStr) and argument.values:
            front = argument.values[0]
        if isinstance(front, ast.Constant) and isinstance(front.value, str):
            # Only what stands before the last dot is certainly a package.
            return front.value.rpartition(".")[0] or None
        return None

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        called = node.func
        by_string = (
            isinstance(called, ast.Name) and called.id in importers
        ) or (
            isinstance(called, ast.Attribute)
            and called.attr == "import_module"
            and isinstance(called.value, ast.Name)
            and called.value.id in importlib_names
        )
        if not by_string:
            continue
        name = written_out(node.args[0])
        # A leading dot is relative to a package, which is kept whole.
        if name and not name.startswith(".") and all(
            part.isidentifier() for part in name.split(".")
        ):
            found.add(name)
    return found


def prune_unreachable(
    bundle: Path,
    entry: Path,
    excluded: tuple[str, ...] = (),
    sources: tuple[Path, ...] = (),
    kept: tuple[str, ...] = (),
) -> int:
    """Drop bundled modules the program cannot import.

    Only a fraction of a Python installation is ever reached: of nearly twelve
    thousand standard-library files, one application touched under two hundred.
    Shipping the rest is the difference between a bundle larger than what other
    compilers produce and one smaller.

    The walk is *static*, so it cannot see an import built from a string. What
    the import machinery reaches by name is kept unconditionally - see
    `_REACHED_BY_NAME` - and a whole package is kept as soon as anything in it
    is reached, because a package's modules routinely import their siblings in
    ways that only run-time knows about.

    `excluded` is where a caller says what the walk cannot work out for itself.
    Pillow is the case that matters: `Image.init()` imports every plugin beside
    it, so a static walk has to keep them all, and each one that is a native
    codec drags its library along - AVIF alone is 2.9 MB in a bundle whose
    program only ever opens a PNG. Naming a module here drops it and anything
    only it referred to. The consequence belongs to whoever passes it: a format
    whose plugin is gone stops being readable, which for Pillow is an
    `UnidentifiedImageError` rather than a crash.

    `kept` is the other direction: modules the program imports by a name
    it works out as it runs, which no reading of the source can find. Each is
    walked as if an `import` had named it, so what it imports is kept too.

    `sources` is the rest of the program: every module of its own that was
    compiled into the executable. They are not in the bundle to be found by
    the walk, and the files beside the entry are only the top of a program
    laid out in packages - `import sqlite3` written in `app/store/db.py` was
    read by nobody, and the bundle came out without sqlite3.
    """

    import shutil

    roots = [
        bundle / "Contents" / "Resources" / "site-packages",
        *(bundle / "Contents" / "lib").glob("python*"),
    ]

    def locate(name: str) -> Path | None:
        for root in roots:
            for candidate in (
                root / (name.replace(".", "/") + ".py"),
                root / name.replace(".", "/") / "__init__.py",
            ):
                if candidate.is_file():
                    return candidate
        return None

    seen: set[str] = set()
    queue = set(_REACHED_BY_NAME) | set(kept)
    own = {entry, *entry.parent.glob("*.py"), *sources}
    for source in sorted(own):
        if not source.is_file():
            # A namespace package of the program's is a directory.
            continue
        queue |= _module_imports(source.read_text(encoding="utf-8", errors="replace"))
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        # A dotted name needs each package above it.
        parts = name.split(".")
        queue |= {".".join(parts[:i]) for i in range(1, len(parts))} - seen
        found = locate(name)
        if found is None:
            continue
        queue |= _module_imports(
            found.read_text(encoding="utf-8", errors="replace")
        ) - seen

    # A package is kept whole, so everything *its* modules need must be kept
    # too - and that is not visible from the package's __init__. `encodings` is
    # the case that proves it: the codec registry imports `encodings.idna` by
    # name, idna imports `stringprep`, and a bundle without stringprep fails
    # with "unknown encoding: idna" from inside socket.getfqdn.
    settled = False
    while not settled:
        settled = True
        for package in {name.split(".")[0] for name in seen}:
            found = locate(package)
            if found is None or found.name != "__init__.py":
                continue
            for module in found.parent.rglob("*.py"):
                for wanted in _module_imports(
                    module.read_text(encoding="utf-8", errors="replace")
                ):
                    if wanted not in seen:
                        seen.add(wanted)
                        parts = wanted.split(".")
                        seen |= {".".join(parts[:i]) for i in range(1, len(parts))}
                        settled = False

    keep_packages = {name.split(".")[0] for name in seen}
    freed = _drop_excluded(roots, excluded)
    for root in roots:
        if not root.is_dir():
            continue
        for item in sorted(root.iterdir()):
            if item.name in {"lib-dynload", "__pycache__"} or item.name.startswith("_"):
                continue
            stem = item.name[:-3] if item.name.endswith(".py") else item.name
            if stem in keep_packages or not (item.is_dir() or item.name.endswith(".py")):
                continue
            freed += sum(f.stat().st_size for f in item.rglob("*") if f.is_file()) \
                if item.is_dir() else item.stat().st_size
            shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink()
        dynload = root / "lib-dynload"
        if dynload.is_dir():
            for module in dynload.glob("*.so"):
                name = module.name.split(".")[0]
                # A private extension is not automatically kept: most of
                # lib-dynload is private, and keeping all of it kept curses,
                # tkinter, the database bindings and everything else the
                # program never mentions. What keeps one is being named -
                # `socket.py` says `import _socket`, and the walk read that.
                if name in seen or name.lstrip("_") in seen:
                    continue
                if name.lstrip("_") in _INTERPRETER_NEEDS:
                    continue
                freed += module.stat().st_size
                module.unlink()
    return freed


def _sources_read_by_name(directory: Path) -> set[Path]:
    """The `.py` files under `directory` that something opens as a *file*.

    Replacing a source with its bytecode is invisible to `import`, and to
    nothing else. OpenCV is the case that showed it: `cv2/__init__.py` joins
    its own directory to `'config.py'` and `'config-3.py'`, checks the path
    exists, and `exec`s what it reads - so a bundle holding `config.pyc`
    stopped at "missing configuration file".

    Two things are asked of the files themselves, and no package is named:

    * a file whose name is not an identifier (`config-3.py`) cannot be
      imported under any spelling, so it is only ever a file to someone;
    * a string in a package's code that ends in `.py` and names a file of that
      package is taken as that file about to be opened. A `{}` in it stands
      for anything, which is how `'config-{}.py'.format(major)` is read.
    """

    import ast
    import re
    import warnings

    kept: set[Path] = set()
    by_package: dict[Path, list[Path]] = {}
    for source in directory.rglob("*.py"):
        if not source.stem.isidentifier():
            kept.add(source)
        by_package.setdefault(source.parent, []).append(source)
    for package, members in by_package.items():
        names = {member.name: member for member in members}
        for member in members:
            try:
                text = member.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if ".py" not in text:
                continue
            try:
                with warnings.catch_warnings():
                    # Somebody else's `"\s"` is theirs to hear about, and not
                    # in the middle of a build of something that imports it.
                    warnings.simplefilter("ignore")
                    tree = ast.parse(text)
            except (SyntaxError, ValueError):
                continue
            for node in ast.walk(tree):
                if not (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and node.value.endswith(".py")
                    and len(node.value) > 3
                ):
                    continue
                # Only the last component: `os.path.join(here, 'sub/x.py')` is
                # rare, and a literal with a directory in it is as likely to
                # be about somebody else's tree.
                spelled = node.value.replace("\\", "/").rsplit("/", 1)[-1]
                if "{" in spelled or "%" in spelled:
                    shape = re.compile(
                        ".*".join(
                            re.escape(piece)
                            for piece in re.split(r"\{[^{}]*\}|%\w", spelled)
                        )
                    )
                    kept.update(
                        found
                        for name, found in names.items()
                        if shape.fullmatch(name)
                    )
                elif spelled in names:
                    kept.add(names[spelled])
    return kept


def compile_bundle_sources(bundle: Path, keep_source: bool = False) -> int:
    """Replace the bundled `.py` files with bytecode, in place.

    Python imports a lone `.pyc` sitting where the `.py` would be, so nothing
    needs to know this happened. It is smaller, and it means the first run does
    not compile the standard library into a bundle it usually cannot write to.

    The application's own modules are not here at all - they are machine code
    inside the executable. This is only what the program *imports*.

    A source that is read as a file stays a source - see
    `_sources_read_by_name` - with its bytecode in `__pycache__`, since it may
    be imported as well. `keep_source` is for what that cannot see: a
    package that finds its files through a name built at run time, or shows
    its own code with `inspect.getsource`. The carried packages then keep
    every `.py`, and the bytecode goes where the interpreter looks for it
    beside a source, `__pycache__/name.cpython-XY.pyc`, so nothing is compiled
    again at startup. The standard library is not included: it is the larger
    half, and it does not look for itself.
    """

    import compileall
    import py_compile

    saved = 0
    packages = bundle / "Contents" / "Resources"
    for directory in (bundle / "Contents" / "lib", packages):
        if not directory.is_dir():
            continue
        # What the installation it was copied from had cached, which is for
        # another optimisation level and checked against times that no longer
        # hold. First, because a kept source's bytecode goes to this place.
        for cache in list(directory.rglob("__pycache__")):
            shutil.rmtree(cache, ignore_errors=True)
        by_name = _sources_read_by_name(directory)
        for source in list(directory.rglob("*.py")):
            if source in by_name and not source.stem.isidentifier():
                # Nothing can import it, so it has no use for bytecode.
                continue
            if source in by_name or (keep_source and directory == packages):
                # Spelled out rather than asked of importlib, which answers
                # with the *building* interpreter's cache directory when it
                # has been told to keep one elsewhere.
                cached = (
                    source.parent
                    / "__pycache__"
                    / f"{source.stem}.{sys.implementation.cache_tag}.pyc"
                )
                try:
                    cached.parent.mkdir(exist_ok=True)
                    py_compile.compile(
                        str(source),
                        cfile=str(cached),
                        doraise=True,
                        optimize=0,
                        invalidation_mode=(
                            py_compile.PycInvalidationMode.UNCHECKED_HASH
                        ),
                    )
                except (py_compile.PyCompileError, SyntaxError, ValueError, OSError):
                    pass
                continue
            target = source.with_suffix(".pyc")
            try:
                py_compile.compile(
                    str(source),
                    cfile=str(target),
                    doraise=True,
                    optimize=2,
                    invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
                )
            except (py_compile.PyCompileError, SyntaxError, ValueError, OSError):
                # A file this interpreter cannot compile - a Python 2 relic in
                # a package's test data, say - is left as source rather than
                # dropped, because something may still import it.
                continue
            saved += source.stat().st_size - target.stat().st_size
            source.unlink()
    return saved


def _named_framework(source: Path) -> Path:
    """The shared library inside a Python.framework a caller pointed at.

    Given the framework, a version inside it, or the library itself - all
    three are things someone reasonably types.
    """
    source = source.expanduser().resolve()
    if source.is_file():
        return source
    for candidate in (
        source / "Python",
        source / "Versions" / "Current" / "Python",
        *sorted(source.glob("Versions/*/Python")),
        *sorted(source.glob("Python.framework/Versions/*/Python")),
        *sorted(source.glob("lib/libpython*.dylib")),
    ):
        if candidate.is_file():
            return candidate
    return source / "Python"


def embed_cpython_in_app(
    bundle: Path, target: str = "darwin-arm64", source: Path | None = None
) -> int:
    """Put this CPython inside a compiled ``.app`` so the bundle can travel.

    A compiled artifact names its interpreter in an ``LC_LOAD_DYLIB``, and dyld
    resolves that before a line of the program runs - so an absolute path to
    the build machine's CPython is a refusal to launch anywhere else, with no
    message from the program at all. Compiled with
    ``@executable_path/../Frameworks/Python``, the bundle needs that file to be
    there, and the interpreter needs its standard library beside it.

    The standard library goes to ``Contents/lib/python3.X`` rather than inside
    the framework, because CPython finds its prefix by walking up from the
    executable looking for ``lib/pythonX.Y/os.py`` - and from
    ``Contents/MacOS`` the first place it looks up is ``Contents``.
    """

    import shutil
    import sysconfig

    from .cabi_tables import _cpython_library

    # A caller may name the framework instead: the running interpreter's is
    # the right one on a Mac and no use at all on a machine that is not one.
    dylib = _named_framework(source) if source is not None else Path(_cpython_library())
    if not dylib.is_file():
        # The path comes from the running interpreter, which reports where it
        # was *built*. On a phone or a tablet that is a machine in a data
        # centre, and the framework named is often for another platform
        # entirely - an iOS one cannot go inside a macOS .app whether it is
        # there or not. Said plainly, because the path alone reads like a
        # missing file rather than a machine that never had it.
        raise FileNotFoundError(
            f"no CPython shared library at {dylib}\n"
            f"  That path comes from this interpreter, which reports where it\n"
            f"  was *built*, not where it is - on a phone or a tablet that is a\n"
            f"  machine in a data centre, and the framework named there may be\n"
            f"  for another platform entirely. An iOS framework cannot go\n"
            f"  inside a macOS bundle in any case.\n"
            f"\n"
            f"  A macOS bundle links against a macOS Python.framework, so one\n"
            f"  has to be here. Either:\n"
            f"    --runtime /path/to/Python.framework   to carry that one, or\n"
            f"    --target windows-x86_64               which downloads its own\n"
            f"                                          interpreter and needs\n"
            f"                                          nothing from this machine"
        )
    frameworks = bundle / "Contents" / "Frameworks"
    frameworks.mkdir(parents=True, exist_ok=True)
    version_directory = dylib.parent
    # A framework says its version in the directory above the library. A
    # portable build does not - it is just a lib/ - so the carried copy is
    # laid out canonically, matching what the executable was linked against.
    import sys as _sys

    canonical = version_directory.parent.name != "Versions"
    carried_name = "Python" if canonical else dylib.name
    version_name = (
        f"{_sys.version_info.major}.{_sys.version_info.minor}"
        if canonical
        else version_directory.name
    )
    # The framework *layout*, not the bare library: the signature on that
    # library seals its neighbouring Resources/Info.plist, so a dylib lifted
    # out on its own is reported as modified and dyld refuses it. The bytes are
    # identical either way - what is missing is the file the seal names.
    carried_version = (
        frameworks / "Python.framework" / "Versions" / version_name
    )
    if carried_version.exists():
        shutil.rmtree(carried_version)
    carried_version.mkdir(parents=True)
    shutil.copy2(dylib, carried_version / carried_name)
    # Only the file the signature seals. The framework's Resources directory
    # is another 76 MB - a second copy of the standard library and the Tcl/Tk
    # frameworks - and nothing loads it from here.
    plist = version_directory / "Resources" / "Info.plist"
    if plist.is_file():
        (carried_version / "Resources").mkdir(parents=True, exist_ok=True)
        shutil.copy2(plist, carried_version / "Resources" / "Info.plist")

    version = sysconfig.get_config_var("py_version_short")
    standard_library = Path(sysconfig.get_path("stdlib"))
    if canonical:
        # The library was carried from somewhere other than this interpreter,
        # so its standard library has to come from there too. Taking this
        # one's produced a macOS bundle holding iOS extension modules -
        # lib-dynload/_socket.cpython-314-iphoneos.fwork - which is a bundle
        # that cannot start, assembled without a complaint.
        beside = dylib.parent.parent / "lib" / f"python{_sys.version_info.major}.{_sys.version_info.minor}"
        if beside.is_dir():
            standard_library = beside
        else:
            found = sorted(dylib.parent.parent.glob("lib/python3.*"))
            if not found:
                raise FileNotFoundError(
                    f"no standard library beside {dylib}; a carried "
                    f"interpreter brings its own"
                )
            standard_library = found[0]
    destination = bundle / "Contents" / "lib" / f"python{version}"
    if destination.exists():
        shutil.rmtree(destination)
    # site-packages is the application's business, not the interpreter's: it
    # is what --site names, and copying it here would bury a second copy.
    shutil.copytree(
        standard_library,
        destination,
        ignore=_baggage(True),
    )
    # The shared libraries python.org's own extension modules link against -
    # OpenSSL for `ssl` and `hashlib`, and the compression libraries - are
    # named by *absolute* path inside those .so files. Carrying the
    # interpreter is not enough: the first `import ssl` on a machine without
    # that framework fails, and every one of those imports is in the standard
    # library rather than anything the application chose.
    carried_libraries = bundle / "Contents" / "lib"
    source_libraries = version_directory / "lib"
    prefix = f"{version_directory.parent.parent}/Versions/{version_directory.name}/lib/"
    if source_libraries.is_dir():
        for library in source_libraries.glob("*.dylib"):
            shutil.copy2(library, carried_libraries / library.name)
    wanted: set[str] = set()
    for module in bundle.rglob("*.so"):
        wanted |= _point_at_carried_libraries(module, prefix, carried_libraries)
    _drop_unreferenced_libraries(carried_libraries, prefix, wanted)
    # Thinned last, so the rewriting above worked on the file as shipped.
    altered = [
        binary
        for binary in (
            *bundle.rglob("*.so"),
            *bundle.rglob("*.dylib"),
            carried_version / carried_name,
        )
        if binary.is_file()
    ]
    for binary in altered:
        if _BUNDLE_ARCHITECTURES[target] is not None:
            _thin_to_arm64(binary, _BUNDLE_ARCHITECTURES[target])
    _resign_carried(altered)
    return sum(
        item.stat().st_size
        for item in (
            *carried_version.rglob("*"),
            *destination.rglob("*"),
            *carried_libraries.glob("*.dylib"),
        )
        if item.is_file()
    )


def drop_unused_libraries(bundle: Path) -> int:
    """Discard carried libraries nothing left in the bundle refers to.

    Worth running *after* the modules have been pruned: the closure is computed
    from the extensions present, and pruning removes extensions. `_curses.so`
    kept ncurses and panel in a bundle for an application with no terminal
    interface, because the library question was settled before the module
    question was.
    """

    freed = 0
    # The bundle's own carried libraries, and then every private directory a
    # wheel brought its own along in. A wheel with native dependencies vendors
    # them beside the extension - Pillow puts nineteen in `PIL/.dylibs` - and
    # those answer to the extensions of *their* package rather than to the
    # bundle at large, so each is closed over separately.
    places = [bundle / "Contents" / "lib"]
    places.extend(
        sorted(
            place
            for place in bundle.rglob(".dylibs")
            if place.is_dir()
        )
    )
    for libraries in places:
        if not libraries.is_dir():
            continue
        before = sum(f.stat().st_size for f in libraries.glob("*.dylib"))
        wanted: set[str] = set()
        # An extension inside the package the libraries belong to, or - for
        # the bundle's own - anywhere in it.
        holders = (
            bundle.rglob("*.so")
            if libraries.parent == bundle / "Contents" / "lib"
            else libraries.parent.rglob("*.so")
        )
        for module in holders:
            wanted |= _referenced_libraries(module, libraries)
        _drop_unreferenced_libraries(libraries, None, wanted)
        freed += before - sum(f.stat().st_size for f in libraries.glob("*.dylib"))
    return freed


def drop_debug_symbols(bundle: Path) -> int:
    """Discard the debug companions that ship beside some wheels.

    A `.dSYM` is a separate bundle holding the DWARF a debugger needs to turn
    an address in a `.so` back into a line of C. Nothing loads it: dyld does
    not look at it, and the import system does not know it exists. A debugger
    finds it by the binary's UUID, on the machine where the debugging happens.

    Wheels that were built with symbols and packed without stripping carry one
    anyway - pyobjc's `_objc` ships 3.6 MB of DWARF beside a 1 MB extension -
    and a bundle that copies site-packages copies it too.
    """

    freed = 0
    for companion in sorted(bundle.rglob("*.dSYM"), key=lambda p: -len(p.parts)):
        if not companion.is_dir():
            continue
        freed += sum(f.stat().st_size for f in companion.rglob("*") if f.is_file())
        shutil.rmtree(companion)
    return freed


def zip_bytecode(bundle: Path, compress: bool = True) -> int:
    """Move the carried stdlib's bytecode into the zip CPython already looks for.

    An interpreter puts `{prefix}/lib/pythonXY.zip` on `sys.path` before the
    directory beside it, whether or not the file exists - so a bundle can hand
    its whole standard library over as one deflated archive and change nothing
    else. No path setup, no import hook: `zipimport` is built in.

    Deflated by default, because it is smaller and costs nothing. Measured on
    a real application, the three forms of the same library, timed round-robin
    so that drift on the machine falls on all of them equally:

        loose, 516 files   8.4 MB   53.5 ms
        stored, one file   8.4 MB   53.4 ms
        deflated           3.5 MB   53.1 ms

    Startup does not distinguish them. Inflating a module is cheap next to
    running it, and the directory searches the archive saves are cheap too, so
    what is left is the 4.9 MB. `store` is kept for a filesystem that already
    compresses, where deflating twice buys nothing.

    Measuring this needed care, and a first attempt got it wrong: run one after
    another rather than interleaved, the same three forms read 62.7, 55.4 and
    66.2 ms, which is a clear result and entirely drift.

    A package holding a native extension is left where it is. `zipimport` can
    read bytecode out of an archive but not map a `.so` out of one - dyld needs
    a file - and a package cannot be half in the archive and half beside it, so
    the whole of such a package stays on disk.
    """

    import zipfile

    library = bundle / "Contents" / "lib"
    roots = sorted(library.glob("python[0-9]*.[0-9]*"))
    if not roots:
        return 0
    root = roots[0]
    # The name CPython computes: no dot, so `python3.14` becomes `python314`.
    archive = library / (root.name.replace(".", "") + ".zip")
    if archive.exists():
        return 0
    native: set[Path] = set()
    for extension in root.rglob("*.so"):
        # Every directory between the extension and the root, and no further:
        # the root holds the extensions' own private directory but is not
        # itself a package, so including it would exclude the whole library.
        for parent in extension.parents:
            if parent == root:
                break
            native.add(parent)
    before = sum(f.stat().st_size for f in root.rglob("*.pyc"))
    packed: list[Path] = []
    method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with zipfile.ZipFile(archive, "w", method, compresslevel=9 if compress else None) as out:
        for module in sorted(root.rglob("*.pyc")):
            if any(parent in native for parent in module.parents):
                continue
            # `__pycache__/os.cpython-314.pyc` is imported as `os`, so the
            # name in the archive is the one the import system will ask for.
            place = module.parent
            name = module.name.split(".")[0]
            if place.name == "__pycache__":
                place = place.parent
            spelled = place.relative_to(root) / (name + ".pyc")
            out.write(module, str(spelled))
            packed.append(module)
    if not packed:
        archive.unlink()
        return 0
    for module in packed:
        module.unlink()
    # A `__pycache__` that held nothing else, and then the package directory
    # that held only it, are both noise once their contents are in the archive.
    for directory in sorted(root.rglob("*"), key=lambda p: -len(p.parts)):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    return before - archive.stat().st_size


def _drop_excluded(roots: list[Path], excluded: tuple[str, ...]) -> int:
    """Delete the modules a caller named, wherever in a kept package they are.

    The walk keeps a package whole, which is right - its modules import their
    siblings in ways only run-time knows - but it means the only way to reach
    inside one is to be told. A name may be either half of a package: the
    Python module `PIL.AvifImagePlugin` or the extension `PIL._avif` that it
    loads, and dropping the codec needs both, since the extension is what the
    2.9 MB library is attached to.
    """

    import shutil

    freed = 0
    for name in excluded:
        parts = name.split(".")
        for root in roots:
            place = root.joinpath(*parts[:-1])
            if not place.is_dir():
                continue
            last = parts[-1]
            for found in (
                place / last,
                place / f"{last}.py",
                place / f"{last}.pyc",
                # An extension carries its interpreter and platform in the
                # name, so it is matched by stem rather than spelled out.
                *place.glob(f"{last}.*.so"),
                *place.glob(f"{last}.so"),
            ):
                if not found.exists():
                    continue
                if found.is_dir():
                    freed += sum(
                        f.stat().st_size for f in found.rglob("*") if f.is_file()
                    )
                    shutil.rmtree(found, ignore_errors=True)
                else:
                    freed += found.stat().st_size
                    found.unlink()
    return freed


def _referenced_libraries(binary: Path, libraries: Path) -> set[str]:
    """Which carried libraries this file names, however it names them."""

    data = binary.read_bytes()
    return {
        library.name
        for library in libraries.glob("*.dylib")
        if library.name.encode() in data
    }


def _drop_unreferenced_libraries(
    libraries: Path, prefix: str | None, wanted: set[str]
) -> None:
    """Follow the closure, then delete what is left over."""

    pending = list(wanted)
    while pending:
        library = libraries / pending.pop()
        if not library.is_file():
            continue
        found = _referenced_libraries(library, libraries) - {library.name}
        pending.extend(found - wanted)
        wanted |= found
    for library in libraries.glob("*.dylib"):
        if library.name not in wanted:
            library.unlink()





#: CPU_TYPE_ARM (12) with the 64-bit ABI bit set, and CPU_TYPE_X86 (7) with it.
_CPU_TYPE_ARM64 = 0x0100000C
_CPU_TYPE_X86_64 = 0x01000007
#: What each darwin target keeps when a carried file is universal.
_BUNDLE_ARCHITECTURES = {
    "darwin-arm64": _CPU_TYPE_ARM64,
    "darwin-x86_64": _CPU_TYPE_X86_64,
    # A universal bundle keeps both, which is the one case where the answer to
    # "which slice do we keep" is "do not do this at all".
    UNIVERSAL_TARGET: None,
}



def _macos_launcher_image(
    command: str,
    target: str,
    info_plist: bytes | None = None,
    code_resources: bytes | None = None,
) -> bytes:
    """The bundle's launcher, thin or universal according to the target.

    A universal bundle needs a universal launcher: it is the file the kernel
    execs, so if it holds only one architecture the bundle runs on only one
    machine however universal everything behind it is. Both are built with the
    same command and the same plist, and each signs that plist into itself.
    """

    if target != UNIVERSAL_TARGET:
        return macos_shell_launcher(
            command,
            machine=target.rpartition("-")[2],
            info_plist=info_plist,
            code_resources=code_resources,
        )
    from .native.formats.universal import write_universal

    return write_universal(
        {
            architecture: macos_shell_launcher(
                command,
                machine=architecture,
                info_plist=info_plist,
                code_resources=code_resources,
            )
            for architecture in UNIVERSAL_SLICES
        }
    )


def _resign_carried(binaries: "list[Path]") -> None:
    """Sign again everything this bundle altered, over what it now is.

    The interpreter and its extension modules arrive signed by whoever built
    them, and this pulls that signature out from under them twice over: the
    standard library is pruned and the framework's `_CodeSignature` goes with
    it, and library paths inside each `.so` are rewritten in place. What is
    left is a signature that describes a bundle which is no longer there.

    That was believed to be harmless, and on Apple silicon it is - the arm64
    bundles run, and have for months, with `codesign` calling the framework
    "invalid Info.plist". A real Intel Mac refuses it: dyld will not load the
    dylib at all, and says so before any of the program runs. Rosetta does not
    refuse it either, so this could only be found on the hardware.

    Signing again with no special slots is what makes it true rather than
    tolerated: an ad-hoc signature over the bytes as they now stand, naming no
    Info.plist and no resource seal, so there is nothing left to disagree with.
    """

    from .macos_seal import SealError, resign

    for binary in binaries:
        try:
            resign(binary)
        except (SealError, OSError, struct.error):
            # A file this cannot re-sign is left as it was rather than
            # truncated: it may carry no signature to replace, which is not
            # something to fail a build over.
            continue

def _thin_to_arm64(binary: Path, wanted: int = _CPU_TYPE_ARM64) -> bool:
    """Keep only this architecture's slice of a universal file.

    Every slice of a universal binary carries its own signature, so lifting one
    out yields a thin file that is still signed - which is why this is safe on
    the interpreter's own library, where an invalid signature is refused.

    Half of what a Mach-O universal binary weighs is an architecture this
    bundle will never execute.
    """

    import struct

    data = binary.read_bytes()
    if len(data) < 8 or data[:4] not in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        return False
    wide = data[:4] == b"\xca\xfe\xba\xbf"
    count = struct.unpack_from(">I", data, 4)[0]
    entry = 32 if wide else 20
    for index in range(count):
        at = 8 + index * entry
        if wide:
            cpu, _sub, offset, size = struct.unpack_from(">IIQQ", data, at)
        else:
            cpu, _sub, offset, size = struct.unpack_from(">IIII", data, at)
        if cpu == wanted:
            binary.write_bytes(data[offset : offset + size])
            return True
    return False


def _point_at_carried_libraries(
    module: Path, prefix: str, libraries: Path
) -> set[str]:
    """Rewrite absolute library references in one extension module.

    The path is patched *in place*, which is what makes this possible at all:
    the replacement is shorter than what it replaces, so the load command keeps
    its size and every offset in the file stays where it was. A longer one
    would mean rebuilding the header.

    The signature this invalidates is not enforced for these: a patched module
    loads. That is not true of the interpreter's own library, whose signature
    seals a neighbouring file - which is why *that* one is copied whole rather
    than edited.
    """

    data = bytearray(module.read_bytes())
    if prefix.encode() not in data:
        return set()
    depth = len(module.parent.relative_to(libraries.parent).parts)
    reach = "/".join([".."] * depth) or "."
    referenced: set[str] = set()
    for library in libraries.glob("*.dylib"):
        old = f"{prefix}{library.name}".encode()
        new = f"@loader_path/{reach}/lib/{library.name}".encode()
        if len(new) > len(old) or old not in data:
            continue
        while (at := data.find(old)) >= 0:
            data[at : at + len(old)] = new + b"\0" * (len(old) - len(new))
        referenced.add(library.name)
    if referenced:
        module.write_bytes(bytes(data))
    return referenced


def _required_suffix(path: Path, suffix: str) -> Path:
    """Append a required artifact suffix without discarding dotted names."""

    return path if path.suffix.lower() == suffix else Path(f"{path}{suffix}")


def _canonical_distribution(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _web_assets(
    bundle_root: Path,
    content_roots: tuple[Path, ...],
) -> list[dict[str, object]]:
    assets: list[dict[str, object]] = []
    files = (
        candidate
        for content_root in content_roots
        for candidate in content_root.rglob("*")
        if candidate.is_file()
    )
    for path in sorted(
        files,
        key=lambda candidate: candidate.relative_to(bundle_root).as_posix(),
    ):
        kind = _WEB_ASSET_KINDS.get(path.suffix.lower())
        if kind is None:
            continue
        assets.append(
            {
                "path": path.relative_to(bundle_root).as_posix(),
                "kind": kind,
                "bytes": path.stat().st_size,
                "sha256": _file_sha256(path),
            }
        )
    return assets


def _windows_app_user_model_id(name: str) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", name)
    product = "".join(part[:1].upper() + part[1:] for part in parts) or "App"
    return f"PythonToBinary.{product}"[:128]


def inspect_wheel(wheel: Path) -> WheelInfo:
    wheel = wheel.expanduser().resolve()
    if not wheel.is_file() or not zipfile.is_zipfile(wheel):
        raise ValueError(f"wheel is not a valid ZIP archive: {wheel}")
    filename_parts = wheel.name[:-4].rsplit("-", 3) if wheel.name.endswith(".whl") else []
    if len(filename_parts) != 4:
        raise ValueError(f"wheel filename does not contain Python/ABI/platform tags: {wheel.name}")
    python_tag, abi_tag, platform_tag = filename_parts[-3:]
    with zipfile.ZipFile(wheel) as archive:
        metadata_names = [
            name
            for name in archive.namelist()
            if name.count("/") == 1 and name.endswith(".dist-info/METADATA")
        ]
        if len(metadata_names) != 1:
            raise ValueError(f"wheel must contain exactly one .dist-info/METADATA: {wheel}")
        metadata = BytesParser(policy=email_policy).parsebytes(
            archive.read(metadata_names[0])
        )
        name = metadata.get("Name")
        if not name:
            raise ValueError(f"wheel metadata has no Name field: {wheel}")
        top_level_name = metadata_names[0].rsplit("/", 1)[0] + "/top_level.txt"
        if top_level_name in archive.namelist():
            top_levels = {
                item.strip().partition(".")[0]
                for item in archive.read(top_level_name).decode("utf-8").splitlines()
                if item.strip()
            }
        else:
            top_levels: set[str] = set()
            for member in archive.namelist():
                relative = _safe_wheel_member(member)
                if relative is None or not relative.parts:
                    continue
                first = relative.parts[0]
                if first.endswith((".dist-info", ".data")):
                    continue
                root = Path(first).stem if first.endswith(".py") else first
                if root.isidentifier():
                    top_levels.add(root)
        requirements = tuple(metadata.get_all("Requires-Dist", []))
    return WheelInfo(
        wheel,
        str(name),
        tuple(sorted(top_levels)),
        requirements,
        python_tag,
        abi_tag,
        platform_tag,
    )


def _wheel_matches_target(wheel: WheelInfo, target: str, python: str) -> None:
    major, minor = (int(part) for part in python.split(".")[:2])
    python_tags = wheel.python_tag.split(".")
    compatible_python = False
    for tag in python_tags:
        match = re.fullmatch(r"cp(\d)(\d+)", tag)
        if tag in {"py3", f"py{major}", f"py{major}{minor}"}:
            compatible_python = True
        elif match:
            tagged = (int(match.group(1)), int(match.group(2)))
            compatible_python = tagged == (major, minor) or (
                wheel.abi_tag == "abi3" and tagged <= (major, minor)
            )
        if compatible_python:
            break
    if not compatible_python:
        raise ValueError(
            f"wheel {wheel.path.name} does not match runtime Python {major}.{minor}"
        )

    platform_tags = wheel.platform_tag.split(".")
    if "any" in platform_tags:
        return
    if target == "windows-x86_64":
        compatible_platform = any(tag == "win_amd64" for tag in platform_tags)
    elif target == "windows-arm64":
        compatible_platform = any(tag == "win_arm64" for tag in platform_tags)
    elif target == "darwin-x86_64":
        compatible_platform = any(
            tag.startswith("macosx_") and tag.endswith(("_x86_64", "_universal2"))
            for tag in platform_tags
        )
    elif target == "darwin-arm64":
        compatible_platform = any(
            tag.startswith("macosx_") and tag.endswith(("_arm64", "_universal2"))
            for tag in platform_tags
        )
    elif target == "linux-x86_64":
        compatible_platform = any(
            "linux" in tag and tag.endswith("_x86_64") for tag in platform_tags
        )
    else:
        compatible_platform = any(
            "linux" in tag and tag.endswith(("_aarch64", "_arm64"))
            for tag in platform_tags
        )
    if not compatible_platform:
        raise ValueError(
            f"wheel {wheel.path.name} does not match target {target}"
        )


def _safe_wheel_member(name: str) -> Path | None:
    """Where a wheel member may land inside the bundle, or None if nowhere.

    The backslash check is not redundant with the `..` one, and leaving it out
    was a hole on Windows only. `..\\..\\outside.txt` is a single atom to
    `PurePosixPath`, so it holds no `..` part and is not absolute - it passes
    - and then `Path(*parts)` on a Windows host splits it on the backslash and
    it is a traversal after all. The sibling check in `runtime_fetch` refused
    the character; this one did not, which is the kind of difference two
    copies of a rule acquire.
    """

    if "\\" in name:
        return None
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        return None
    parts = list(path.parts)
    if parts[0].endswith(".data"):
        if len(parts) < 3 or parts[1] not in {"purelib", "platlib"}:
            return None
        parts = parts[2:]
    if not parts:
        return None
    return Path(*parts)


def extract_wheel(
    wheel: Path,
    destination: Path,
    *,
    compact: bool = False,
) -> int:
    """Install a wheel as data, without pip or executing package code."""
    count = 0
    with zipfile.ZipFile(wheel) as archive:
        for info in archive.infolist():
            relative = _safe_wheel_member(info.filename)
            unix_mode = (info.external_attr >> 16) & 0xFFFF
            if (
                relative is None
                or info.is_dir()
                or stat.S_ISLNK(unix_mode)
                or (
                    compact
                    and any(
                        part.lower()
                        in {
                            "__pycache__",
                            ".pytest_cache",
                            "pyobjctest",
                            "test",
                            "tests",
                        }
                        for part in relative.parts
                    )
                )
            ):
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            if unix_mode:
                target.chmod(unix_mode & 0o777)
            count += 1
    return count


def cache_bytecode(root: Path, python_version: str) -> int:
    """Write the bytecode of every source under `root` beside it.

    A frozen bundle is started with bytecode writing turned off, since it is
    usually somewhere it may not write to. Without this the interpreter then
    compiles every module it imports from source, again on each start: a
    program importing a dozen standard modules took four times as long to
    reach its first line as the same program run from an installed Python.

    The files go where an interpreter looks for them beside a source,
    `__pycache__/name.cpython-XY.pyc`, and are marked as never to be checked
    against the source: unpacking a one-file bundle gives every file a new
    time, which would otherwise make all of them stale. The sources stay, for
    tracebacks and for whatever reads its own code.

    Bytecode belongs to one minor version of Python. When the bundle carries
    another than the one building it, nothing is written and the bundle is as
    it was. Returns how many files were written.
    """

    import py_compile

    if python_version.split(".")[:2] != [
        str(sys.version_info.major),
        str(sys.version_info.minor),
    ]:
        return 0
    written = 0
    for source in list(root.rglob("*.py")):
        if not source.stem.isidentifier():
            # Nothing can import it by that name.
            continue
        cached = (
            source.parent
            / "__pycache__"
            / f"{source.stem}.{sys.implementation.cache_tag}.pyc"
        )
        try:
            cached.parent.mkdir(exist_ok=True)
            py_compile.compile(
                str(source),
                cfile=str(cached),
                # What a traceback names; the place it was built is gone.
                dfile=source.relative_to(root).as_posix(),
                doraise=True,
                optimize=0,
                invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
            )
        except (py_compile.PyCompileError, SyntaxError, ValueError, OSError):
            # A file this interpreter cannot compile stays a source alone.
            continue
        written += 1
    return written


def _copy_stdlib(source: Path, destination: Path, compact: bool = False) -> None:
    patterns = [
        "site-packages",
        "__pycache__",
        "*.pyc",
        "*.pyo",
        "test",
        "tests",
        "idlelib",
        "ensurepip",
    ]
    if compact:
        patterns.extend(
            [
                "config-*",
                "lib2to3",
                "turtledemo",
                "tkinter",
                "unittest",
                "pydoc_data",
            ]
        )
    ignored = shutil.ignore_patterns(*patterns)
    shutil.copytree(source, destination, ignore=ignored)


def _freeze_current_runtime(
    destination: Path, compact: bool = False
) -> tuple[Path, dict[str, str]]:
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    stdlib = Path(sysconfig.get_path("stdlib"))
    if sys.platform == "darwin" and sysconfig.get_config_var("PYTHONFRAMEWORK"):
        framework_name = str(sysconfig.get_config_var("PYTHONFRAMEWORK"))
        framework = destination / f"{framework_name}.framework"
        version_root = framework / "Versions" / version
        version_root.mkdir(parents=True)
        framework_binary = Path(sys.base_prefix) / framework_name
        shutil.copy2(framework_binary, version_root / framework_name)
        executable = version_root / "bin" / "python3"
        executable.parent.mkdir()
        # Use the normal framework command-line executable. Modern python.org
        # Python.app executables are signed together with their original app
        # Info.plist and are killed by macOS if copied out of that bundle.
        # The bin/python executable has an independent signature and relocates
        # through DYLD_FRAMEWORK_PATH without a post-build codesign step.
        executable_source = Path(sys.executable).resolve()
        framework_executable = (
            Path(sys.base_prefix)
            / "Resources"
            / "Python.app"
            / "Contents"
            / "MacOS"
            / "Python"
        )
        if not executable_source.is_file():
            executable_source = framework_executable
        shutil.copy2(executable_source, executable)
        # Some framework builds ship a `bin/python3` that is a stub: it finds
        # the real interpreter at `Resources/Python.app/Contents/MacOS/Python`
        # and hands over to it. Homebrew's is one - 52 KB, with that path
        # written inside it - so a bundle carrying only `bin/python3` built
        # cleanly, reported success, and then died at start-up with a
        # `posix_spawn` error naming a file the bundle did not have.
        #
        # Asked of the executable rather than assumed of the distribution:
        # the stub says where it is going, so the test is whether it says so.
        # A build whose `bin/python3` is the interpreter itself carries
        # nothing extra.
        app_relative = Path("Resources") / "Python.app"
        source_app = Path(sys.base_prefix) / app_relative
        if source_app.is_dir() and b"Resources/Python.app/Contents/MacOS/Python" in (
            executable_source.read_bytes()
        ):
            shutil.copytree(source_app, version_root / app_relative)
        _copy_stdlib(stdlib, version_root / "lib" / f"python{version}", compact)
        # The framework arrives signed as a *bundle*: its code directory hashes
        # an Info.plist and a `_CodeSignature` that are not carried, and the
        # standard library beside it has been pruned besides. What ships is
        # therefore a signature describing something that is not there, and
        # `codesign` says so - "invalid Info.plist".
        #
        # That was taken for harmless because the bundles ran. They ran on
        # Apple silicon, and under Rosetta, neither of which refuses the load.
        # A real Intel Mac does: dyld will not map the dylib at all, so the
        # program fails before any of it runs, naming a library that is
        # sitting right where it was put. Signed again over the bytes as they
        # now stand, with no special slots, there is nothing left to disagree.
        _resign_carried([version_root / framework_name, executable])
        return executable, {
            "PYTHONHOME": str(version_root.relative_to(destination.parent)),
            "DYLD_FRAMEWORK_PATH": str(destination.relative_to(destination.parent)),
        }
    if os.name == "nt":
        executable = destination / "python.exe"
        shutil.copy2(Path(sys.executable), executable)
        for candidate in Path(sys.base_prefix).glob("python*.dll"):
            shutil.copy2(candidate, destination / candidate.name)
        _copy_stdlib(stdlib, destination / "Lib", compact)
        return executable, {"PYTHONHOME": str(destination.relative_to(destination.parent))}

    executable = destination / "bin" / "python3"
    executable.parent.mkdir(parents=True)
    shutil.copy2(Path(sys.executable).resolve(), executable)
    library_directory = Path(str(sysconfig.get_config_var("LIBDIR") or ""))
    library_name = str(sysconfig.get_config_var("LDLIBRARY") or "")
    if library_name and (library_directory / library_name).is_file():
        (destination / "lib").mkdir()
        shutil.copy2(library_directory / library_name, destination / "lib" / library_name)
    _copy_stdlib(stdlib, destination / "lib" / f"python{version}", compact)
    return executable, {
        "PYTHONHOME": str(destination.relative_to(destination.parent)),
        "LD_LIBRARY_PATH": str((destination / "lib").relative_to(destination.parent)),
    }


def create_runtime_pack(
    output: Path,
    *,
    compact: bool = False,
    clean: bool = False,
    universal: bool = False,
) -> RuntimePackResult:
    """Snapshot the current target-compatible CPython runtime for later reuse.

    `universal` labels the pack `darwin-universal2`, which is what stops a
    bundle built from it being thinned to one architecture. It is asked for
    rather than detected: python.org's framework is universal whether or not
    anyone wants a universal bundle out of it, and quietly keeping both slices
    would double the size of every bundle built the way they always were.
    """

    output = output.expanduser().resolve()
    if output.exists() and not clean:
        raise FileExistsError(f"output already exists: {output} (use --clean)")
    if output.exists():
        if output.is_dir():
            shutil.rmtree(output)
        else:
            output.unlink()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="py2bin-runtime-pack-", dir=output.parent
    ) as temporary:
        stage = Path(temporary) / output.name
        stage.mkdir()
        runtime_root = stage if os.name == "nt" else stage / "runtime"
        if runtime_root != stage:
            runtime_root.mkdir()
        executable, environment = _freeze_current_runtime(
            runtime_root, compact=compact
        )
        target = host_target()
        if universal:
            if not target.startswith("darwin-"):
                raise ValueError(
                    f"a universal runtime pack is a macOS one; this host is "
                    f"{target}"
                )
            from .native.formats.universal import read_universal

            if not read_universal(executable.read_bytes()):
                raise ValueError(
                    f"{executable} carries one architecture, so a pack made "
                    f"from it cannot be universal. python.org's framework is "
                    f"universal2; a Homebrew or pyenv interpreter is not."
                )
            target = UNIVERSAL_TARGET
        python = (
            f"{sys.version_info.major}.{sys.version_info.minor}."
            f"{sys.version_info.micro}"
        )
        write_runtime_manifest(
            stage,
            target=target,
            python=python,
            executable=executable.relative_to(stage),
            environment=environment,
        )
        stage.replace(output)
    files = [path for path in output.rglob("*") if path.is_file()]
    return RuntimePackResult(
        output,
        len(files),
        sum(path.stat().st_size for path in files),
        target,
        python,
    )


def _shell_launcher(path: Path, runtime: Path, environment: dict[str, str]) -> None:
    lines = [
        "#!/bin/sh",
        "set -eu",
        'case "$0" in /*) SELF="$0" ;; *) SELF="$PWD/$0" ;; esac',
        'ROOT=${SELF%/*}',
        'ROOT=$(CDPATH= cd -- "$ROOT" && pwd)',
    ]
    for key, relative in environment.items():
        lines.append(f'export {key}="$ROOT/{relative}"')
    lines.extend(
        [
            'export PYTHONNOUSERSITE=1',
            'export PYTHONDONTWRITEBYTECODE=1',
            'export PYTHONPATH="$ROOT/app:$ROOT/site-packages"',
            f'exec "$ROOT/{runtime.as_posix()}" -s "$ROOT/py2bin_bootstrap.py" "$@"',
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _frozen_macos_app(
    payload: Path,
    app: Path,
    name: str,
    payload_launcher: Path,
    icon: Path | None,
    runtime: Path,
    environment: dict[str, str],
    target: str,
) -> Path:
    contents = app / "Contents"
    resources = contents / "Resources"
    macos = contents / "MacOS"
    resources.mkdir(parents=True)
    macos.mkdir()
    icon_filename = install_macos_icon(icon, resources)
    bundle = resources / "bundle"
    payload.replace(bundle)
    info_plist = macos_info_plist(name, name, icon_filename)
    resource_files = {
        path.relative_to(contents).as_posix(): path
        for path in resources.rglob("*")
        if path.is_file()
    }
    code_resources = plistlib.dumps(
        {
            "files": {
                relative: hashlib.sha1(path.read_bytes()).digest()
                for relative, path in resource_files.items()
            },
            "files2": {
                relative: {"hash2": hashlib.sha256(path.read_bytes()).digest()}
                for relative, path in resource_files.items()
            },
            "rules": {
                "^Resources/": True,
                "^Resources/.*\\.lproj/": {"optional": True, "weight": 1000},
                "^Resources/.*\\.lproj/locversion.plist$": {
                    "omit": True,
                    "weight": 1100,
                },
                "^Resources/Base\\.lproj/": {"weight": 1010},
                "^version.plist$": True,
            },
            "rules2": {
                ".*\\.dSYM($|/)": {"weight": 11},
                "^(.*/)?\\.DS_Store$": {"omit": True, "weight": 2000},
                "^(Frameworks|SharedFrameworks|PlugIns|Plug-ins|XPCServices|Helpers|MacOS)/": {
                    "nested": True,
                    "weight": 10,
                },
                "^.*": True,
                "^Info\\.plist$": {"omit": True, "weight": 20},
                "^PkgInfo$": {"omit": True, "weight": 20},
                "^Resources/": {"weight": 20},
            },
        },
        fmt=plistlib.FMT_XML,
        sort_keys=True,
    )
    signature_directory = contents / "_CodeSignature"
    signature_directory.mkdir()
    (signature_directory / "CodeResources").write_bytes(code_resources)
    payload_launcher.relative_to(payload)  # validate that the launcher belongs to the payload
    launcher = macos / name
    exports = " ".join(
        f'export {key}="$ROOT/{relative}";'
        for key, relative in environment.items()
    )
    command = (
        'set -eu; SELF="$0"; CONTENTS=${SELF%/*/*}; '
        'ROOT="$CONTENTS/Resources/bundle"; '
        'export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1; '
        f"{exports} "
        'export PYTHONPATH="$ROOT/app:$ROOT/site-packages"; '
        f'exec "$ROOT/{runtime.as_posix()}" -B -s "$ROOT/py2bin_bootstrap.py" "$@"'
    )
    launcher.write_bytes(
        _macos_launcher_image(command, target, info_plist, code_resources)
    )
    launcher.chmod(0o755)
    (contents / "Info.plist").write_bytes(info_plist)
    return launcher


def _frozen_macos_onefile_app(
    payload: Path,
    app: Path,
    name: str,
    payload_launcher: Path,
    icon: Path | None,
    target: str,
) -> Path:
    """Create the mandatory .app shell around one embedded payload file."""

    contents = app / "Contents"
    resources = contents / "Resources"
    macos = contents / "MacOS"
    resources.mkdir(parents=True)
    macos.mkdir()
    icon_filename = install_macos_icon(icon, resources)
    info_plist = macos_info_plist(name, name, icon_filename)
    resource_files = {
        path.relative_to(contents).as_posix(): path
        for path in resources.rglob("*")
        if path.is_file()
    }
    code_resources = plistlib.dumps(
        {
            "files": {
                relative: hashlib.sha1(path.read_bytes()).digest()
                for relative, path in resource_files.items()
            },
            "files2": {
                relative: {"hash2": hashlib.sha256(path.read_bytes()).digest()}
                for relative, path in resource_files.items()
            },
            "rules": {
                "^Resources/": True,
                "^Resources/.*\\.lproj/": {"optional": True, "weight": 1000},
                "^Resources/.*\\.lproj/locversion.plist$": {
                    "omit": True,
                    "weight": 1100,
                },
                "^Resources/Base\\.lproj/": {"weight": 1010},
                "^version.plist$": True,
            },
            "rules2": {
                ".*\\.dSYM($|/)": {"weight": 11},
                "^(.*/)?\\.DS_Store$": {"omit": True, "weight": 2000},
                "^(Frameworks|SharedFrameworks|PlugIns|Plug-ins|XPCServices|Helpers|MacOS)/": {
                    "nested": True,
                    "weight": 10,
                },
                "^.*": True,
                "^Info\\.plist$": {"omit": True, "weight": 20},
                "^PkgInfo$": {"omit": True, "weight": 20},
                "^Resources/": {"weight": 20},
            },
        },
        fmt=plistlib.FMT_XML,
        sort_keys=True,
    )
    launcher = macos / name
    create_onefile(
        payload,
        launcher,
        target=target,
        launcher=payload_launcher,
        info_plist=info_plist,
        code_resources=code_resources,
    )
    (contents / "Info.plist").write_bytes(info_plist)
    signature_directory = contents / "_CodeSignature"
    signature_directory.mkdir()
    (signature_directory / "CodeResources").write_bytes(code_resources)
    return launcher


def default_fetch_cache() -> Path:
    """Where verified downloads are cached between builds."""

    override = os.environ.get("PY2BIN_CACHE_DIR")
    root = Path(override) if override else Path.home() / ".cache" / "py2bin"
    return root / "fetch"


def _auto_fetch_runtime(
    target: str,
    fetch_cache: Path | None,
    fetch_lock: Path | None,
    fetch_python: str | None,
) -> Path:
    """Download and verify a target CPython runtime pack."""

    from .runtime_fetch import FetchError, FetchLock, fetch_windows_runtime

    cache = (fetch_cache or default_fetch_cache()).expanduser().resolve()
    version = fetch_python or _DEFAULT_FETCH_PYTHON
    destination = cache / "runtimes" / f"cpython-{version}-{target}"
    lock = FetchLock.load(fetch_lock)
    lock.path = fetch_lock
    if destination.is_dir() and (destination / "py2bin-runtime.json").is_file():
        return destination
    try:
        fetch_windows_runtime(
            version,
            target,
            destination,
            cache=cache / "blobs",
            lock=lock,
            clean=True,
        )
    except FetchError as error:
        raise ValueError(
            f"could not fetch a {target} CPython runtime: {error}"
        ) from error
    return destination


def _auto_fetch_wheels(
    missing: set[str],
    target: str,
    python_version: str,
    fetch_cache: Path | None,
    fetch_lock: Path | None,
) -> tuple[Path, ...]:
    """Download verified target wheels for every missing distribution."""

    from .runtime_fetch import FetchError, FetchLock, fetch_wheel

    cache = (fetch_cache or default_fetch_cache()).expanduser().resolve()
    output = cache / "wheels" / target
    lock = FetchLock.load(fetch_lock)
    lock.path = fetch_lock
    fetched: list[Path] = []
    failures: list[str] = []
    short_version = ".".join(python_version.split(".")[:2])
    for project in sorted(missing):
        try:
            result = fetch_wheel(
                project,
                target,
                short_version,
                output,
                cache=cache / "blobs",
                lock=lock,
            )
        except FetchError as error:
            failures.append(f"{project}: {error}")
            continue
        fetched.append(result.path)
    lock.save()
    if failures:
        raise ValueError(
            "could not fetch every target wheel:\n  " + "\n  ".join(failures)
        )
    return tuple(fetched)


def _missing_pack_wheels(analysis, wheels: tuple[WheelInfo, ...]) -> set[str]:
    """Distributions a runtime-pack build still needs a target wheel for.

    This mirrors :func:`_validate_pack_wheel_closure`, which reports the same
    set as an error. Unresolved imports are included by their import name so a
    project that is only reachable as a bare import can still be fetched.
    """

    by_name = {_canonical_distribution(wheel.name) for wheel in wheels}
    by_top_level = {
        top_level: wheel for wheel in wheels for top_level in wheel.top_levels
    }
    required = {_canonical_distribution(name) for name in analysis.distributions}
    for module in analysis.modules:
        wheel = by_top_level.get(module.partition(".")[0])
        if wheel is not None:
            required.add(_canonical_distribution(wheel.name))
    missing = {name for name in required if name not in by_name}
    return missing


def _unmapped_imports(analysis, wheels: tuple[WheelInfo, ...]) -> set[str]:
    """Bare imports with no wheel and no distribution behind them."""

    by_top_level = {
        top_level for wheel in wheels for top_level in wheel.top_levels
    }
    return {
        unresolved
        for unresolved in analysis.unresolved
        if unresolved not in by_top_level
    }


def _missing_wheel_requirements(wheels: tuple[WheelInfo, ...]) -> set[str]:
    """Unsatisfied unconditional requirements of the supplied wheels."""

    by_name = {_canonical_distribution(wheel.name) for wheel in wheels}
    missing: set[str] = set()
    for wheel in wheels:
        for requirement in wheel.requirements:
            # Requirements carrying an environment marker are conditional and
            # are left to the caller, matching the validator below.
            if ";" in requirement:
                continue
            match = _REQUIREMENT_NAME.match(requirement)
            if not match:
                continue
            dependency = _canonical_distribution(match.group(1))
            if dependency not in by_name:
                missing.add(dependency)
    return missing


def _validate_pack_wheel_closure(
    analysis,
    wheels: tuple[WheelInfo, ...],
    dependency_mode: str,
) -> None:
    by_name = {_canonical_distribution(wheel.name): wheel for wheel in wheels}
    by_top_level = {
        top_level: wheel
        for wheel in wheels
        for top_level in wheel.top_levels
    }
    required = {
        _canonical_distribution(name) for name in analysis.distributions
    }
    for module in analysis.modules:
        wheel = by_top_level.get(module.partition(".")[0])
        if wheel is not None:
            required.add(_canonical_distribution(wheel.name))
    for unresolved in tuple(analysis.unresolved):
        wheel = by_top_level.get(unresolved)
        if wheel is not None:
            analysis.unresolved.remove(unresolved)
            required.add(_canonical_distribution(wheel.name))
    if analysis.unresolved:
        raise ValueError(
            "runtime-pack build has unresolved imports without target wheels: "
            + ", ".join(sorted(analysis.unresolved))
        )
    missing = required - by_name.keys()
    if missing:
        raise ValueError(
            "runtime-pack build requires target wheels for: "
            + ", ".join(sorted(missing))
        )
    if dependency_mode == "closure":
        pending = list(required)
        visited: set[str] = set()
        while pending:
            name = pending.pop()
            if name in visited:
                continue
            visited.add(name)
            wheel = by_name[name]
            for requirement in wheel.requirements:
                # Requirements with environment markers cannot be evaluated
                # safely without executing a third-party marker engine. The
                # target pack author supplies those conditionally.
                if ";" in requirement:
                    continue
                match = _REQUIREMENT_NAME.match(requirement)
                if not match:
                    continue
                dependency = _canonical_distribution(match.group(1))
                if dependency not in by_name:
                    raise ValueError(
                        f"wheel {wheel.path.name} requires target wheel "
                        f"{match.group(1)!r}; supply the complete wheel closure"
                    )
                pending.append(dependency)


def freeze(
    entry: Path,
    output: Path,
    source_root: Path | None = None,
    includes: tuple[str, ...] = (),
    excludes: tuple[str, ...] = (),
    wheels: tuple[Path, ...] = (),
    dependency_mode: str = "closure",
    clean: bool = False,
    *,
    app: bool = False,
    name: str | None = None,
    icon: Path | None = None,
    publisher: "Identity | str | None" = None,
    compact: bool = False,
    runtime_pack: Path | None = None,
    target: str | None = None,
    onefile: bool = True,
    auto_fetch: bool = False,
    fetch_cache: Path | None = None,
    fetch_lock: Path | None = None,
    fetch_python: str | None = None,
    fetch_map: dict[str, str] | None = None,
) -> FreezeResult:
    """Create a no-installed-Python bundle for a compatible target runtime."""
    fetch_map = dict(fetch_map or {})
    entry = entry.expanduser().resolve()
    output = output.expanduser().resolve()
    source_root = (source_root or entry.parent).expanduser().resolve()
    name = name or (
        output.stem
        if output.suffix.lower() in {".app", ".bin", ".exe"}
        else output.name
    )
    if (
        auto_fetch
        and runtime_pack is None
        and target is not None
        and target != host_target()
    ):
        # The build machine has no runtime for this target, but the target's
        # CPython is published, so retrieve and verify it instead of failing.
        runtime_pack = _auto_fetch_runtime(
            target, fetch_cache, fetch_lock, fetch_python
        )
    runtime_pack_info = (
        inspect_runtime_pack(runtime_pack) if runtime_pack is not None else None
    )
    bundle_target = (
        runtime_pack_info.target if runtime_pack_info is not None else host_target()
    )
    if target is not None and target != bundle_target:
        requirement = (
            f"runtime pack for {target}"
            if runtime_pack_info is not None
            else f"--runtime-pack for {target}"
        )
        raise ValueError(
            f"requested target {target} does not match available runtime "
            f"{bundle_target}; supply {requirement}"
        )
    runtime_python_version = (
        runtime_pack_info.python
        if runtime_pack_info is not None
        else f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    macos_app = app and bundle_target.startswith("darwin-")
    windows_app = app and bundle_target.startswith("windows-")
    if app:
        if not (macos_app or windows_app):
            raise ValueError(
                "--app currently requires a macOS or Windows runtime"
            )
        if macos_app:
            output = _required_suffix(output, ".app")
        elif windows_app and onefile:
            output = _required_suffix(output, ".exe")
    elif onefile:
        required_suffix = ".exe" if bundle_target.startswith("windows-") else ".bin"
        output = _required_suffix(output, required_suffix)
    if icon is not None and not (
        app or bundle_target.startswith("windows-")
    ):
        raise ValueError("--icon requires a macOS app or Windows executable")
    if publisher is not None:
        from .icons import where_it_is_said

        publisher = Identity.of(publisher)
        can_say, why = where_it_is_said(publisher, bundle_target, macos_app)
        if not can_say:
            # Said rather than dropped: a name somebody chose and then cannot
            # find anywhere in what was built looks like a bug in the build.
            raise ValueError(f"{why} (--publisher and its neighbours)")
    if icon is not None:
        icon = icon.expanduser().resolve()
        if not icon.is_file():
            raise FileNotFoundError(f"icon does not exist: {icon}")
    if not entry.is_file():
        raise FileNotFoundError(f"entry script does not exist: {entry}")
    if not entry.is_relative_to(source_root):
        raise ValueError("entry must be inside source_root")
    missing_wheels = [str(path) for path in wheels if not path.expanduser().is_file()]
    if missing_wheels:
        raise FileNotFoundError("wheel does not exist: " + ", ".join(missing_wheels))
    wheel_infos = tuple(inspect_wheel(wheel) for wheel in wheels)
    for wheel_info in wheel_infos:
        _wheel_matches_target(wheel_info, bundle_target, runtime_python_version)
    if output.exists() and not clean:
        raise FileExistsError(f"output already exists: {output} (use --clean)")
    if output.exists():
        if output.is_dir():
            shutil.rmtree(output)
        else:
            output.unlink()

    analysis_mode = (
        "imported"
        if runtime_pack_info is not None and dependency_mode == "closure"
        else dependency_mode
    )
    analysis = analyze(entry, source_root, includes, excludes, analysis_mode)
    if runtime_pack_info is not None:
        if auto_fetch:
            missing = _missing_pack_wheels(analysis, wheel_infos)
            # An import name is not a PyPI project name, and the two namespaces
            # are not even close for common packages ("webview" is pywebview,
            # "PIL" is pillow). Fetching a project guessed from an import name
            # could install an unrelated or hostile package, so require an
            # explicit mapping instead of guessing.
            unmapped = _unmapped_imports(analysis, wheel_infos)
            for module in sorted(unmapped):
                project = fetch_map.get(module)
                if project is None:
                    raise ValueError(
                        f"cannot auto-fetch a wheel for the bare import {module!r}: "
                        "an import name is not a PyPI project name. Supply "
                        f"--fetch-map {module}=PROJECT, or provide the wheel with "
                        "--wheel/--wheel-dir."
                    )
                missing.add(_canonical_distribution(project))
            # Fetch, then follow each new wheel's own requirements, until the
            # closure is satisfied. The round limit stops a dependency cycle or
            # a mis-resolving index from looping forever.
            for _round in range(16):
                if not missing:
                    break
                extra = _auto_fetch_wheels(
                    missing,
                    bundle_target,
                    runtime_python_version,
                    fetch_cache,
                    fetch_lock,
                )
                wheel_infos = (
                    *wheel_infos,
                    *(inspect_wheel(path) for path in extra),
                )
                wheels = (*wheels, *extra)
                missing = _missing_pack_wheels(analysis, wheel_infos)
                if dependency_mode == "closure":
                    missing |= _missing_wheel_requirements(wheel_infos)
        _validate_pack_wheel_closure(analysis, wheel_infos, dependency_mode)
        analysis.distributions = {wheel.name for wheel in wheel_infos}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="py2bin-freeze-", dir=output.parent) as temporary:
        stage = Path(temporary) / "payload"
        stage.mkdir()
        excluded = [Path(temporary)]
        if runtime_pack is not None:
            excluded.append(runtime_pack.expanduser().resolve())
        excluded.extend(wheel.path for wheel in wheel_infos)
        _copy_project(source_root, stage / "app", tuple(excluded))
        packages = stage / "site-packages"
        packages.mkdir()
        if runtime_pack_info is None:
            for distribution in sorted(analysis.distributions, key=str.lower):
                _copy_distribution(distribution, packages, compact=compact)
        for wheel in wheels:
            extract_wheel(
                wheel.expanduser().resolve(),
                packages,
                compact=compact,
            )

        if runtime_pack is not None:
            installed_pack = install_runtime_pack(
                runtime_pack,
                stage,
                compact=compact,
            )
            runtime_executable = stage / installed_pack.executable
            runtime_environment = installed_pack.environment
        else:
            runtime_root = stage if os.name == "nt" else stage / "runtime"
            if runtime_root != stage:
                runtime_root.mkdir()
            runtime_executable, runtime_environment = _freeze_current_runtime(
                runtime_root, compact=compact
            )
        runtime_relative = runtime_executable.relative_to(stage)
        entry_relative = entry.relative_to(source_root).as_posix()
        windows_app_id = (
            _windows_app_user_model_id(name) if windows_app else None
        )
        manifest = {
            "schema": 1,
            "entry": entry_relative,
            "python": runtime_python_version,
            "target": bundle_target,
            "distributions": sorted(analysis.distributions, key=str.lower),
            "wheels": [path.name for path in wheels],
            "compact": compact,
            "web_assets": _web_assets(
                stage,
                (stage / "app", packages),
            ),
            "windows_app_user_model_id": windows_app_id,
        }
        (stage / "py2bin-freeze.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        bootstrap_entry = repr(entry_relative)
        bootstrap_app_id = repr(windows_app_id)
        (stage / "py2bin_bootstrap.py").write_text(
            "import os, sys\n"
            f"_ENTRY = {bootstrap_entry}\n"
            f"_WINDOWS_APP_ID = {bootstrap_app_id}\n"
            # `runpy.run_path` is the obvious way to start the entry and is
            # not quite what the interpreter does with a script named on its
            # command line: it sets `__package__` to the empty string where a
            # script has None. Small, and the kind of difference that only
            # shows up inside somebody else's library - `if __package__ is
            # None` is as common a way to ask "am I a script?" as the falsy
            # test is, and it reads the other way. `__loader__` is set for the
            # same reason: the source really is in the bundle.
            "def _run(entry):\n"
            "    import builtins, importlib.machinery, types\n"
            "    module = types.ModuleType('__main__')\n"
            # In `__main__` this is the builtins *module*; anywhere else it is
            # that module's dictionary. `exec` puts the dictionary in when the
            # globals have none, so it has to be set before rather than after.
            "    module.__builtins__ = builtins\n"
            "    module.__file__ = entry\n"
            "    module.__package__ = None\n"
            "    module.__spec__ = None\n"
            "    module.__loader__ = importlib.machinery.SourceFileLoader(\n"
            "        '__main__', entry)\n"
            "    sys.modules['__main__'] = module\n"
            "    with open(entry, 'rb') as stream:\n"
            "        source = stream.read()\n"
            "    exec(compile(source, entry, 'exec'), module.__dict__)\n"
            "def main(from_site=False):\n"
            "    root = os.path.dirname(os.path.abspath(__file__))\n"
            "    if _WINDOWS_APP_ID and sys.platform == 'win32':\n"
            "        try:\n"
            "            import ctypes\n"
            "            setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID\n"
            "            setter.argtypes = [ctypes.c_wchar_p]\n"
            "            setter.restype = ctypes.c_long\n"
            "            setter(_WINDOWS_APP_ID)\n"
            "        except BaseException:\n"
            "            pass\n"
            "    app_root = os.path.join(root, 'app')\n"
            "    sys.path[:0] = [app_root, os.path.join(root, 'site-packages')]\n"
            "    entry = os.path.join(app_root, *_ENTRY.split('/'))\n"
            "    sys.argv[0] = entry\n"
            "    os.environ['PY2BIN_BUNDLE_ROOT'] = root\n"
            "    if not from_site:\n"
            "        _run(entry)\n"
            "        return\n"
            "    status = 0\n"
            "    try:\n"
            "        _run(entry)\n"
            "    except SystemExit as error:\n"
            "        status = error.code if isinstance(error.code, int) else 1\n"
            "    except BaseException:\n"
            "        import traceback\n"
            "        report = traceback.format_exc()\n"
            "        try:\n"
            "            with open(os.path.join(root, 'py2bin-error.log'), 'w', encoding='utf-8') as stream:\n"
            "                stream.write(report)\n"
            "        except BaseException:\n"
            "            pass\n"
            "        try:\n"
            "            if sys.stderr is not None:\n"
            "                sys.stderr.write(report)\n"
            "        except BaseException:\n"
            "            pass\n"
            "        status = 1\n"
            "    for stream in (sys.stdout, sys.stderr):\n"
            "        try:\n"
            "            if stream is not None:\n"
            "                stream.flush()\n"
            "        except BaseException:\n"
            "            pass\n"
            "    os._exit(status)\n"
            "if __name__ == '__main__': main()\n",
            encoding="utf-8",
            newline="\n",
        )
        if bundle_target.startswith("windows-"):
            # Beside the interpreter, not at the bundle root. This launcher is
            # a copy of python.exe, so it imports pythonXY.dll by name, and
            # Windows resolves an executable's imports from the directory the
            # executable is in. Moving it to the root left it apart from that
            # DLL - and from pythonXY.zip, which its path file names - so
            # CreateProcess failed outright and nothing ever ran.
            #
            # It only ever worked because of where the runtime is staged: built
            # on Windows the runtime *is* the bundle root, so root and beside
            # were the same place. Cross-built, the pack keeps its own
            # `runtime/` directory and they are not. The freeze tier had only
            # been run natively.
            launcher = runtime_executable.parent / f"{name}.exe"
            runtime_path_files = tuple(
                runtime_executable.parent.glob("python*._pth")
            )
            launcher_source = runtime_executable
            if windows_app:
                windowed_runtime = runtime_executable.with_name("pythonw.exe")
                if not windowed_runtime.is_file():
                    raise ValueError(
                        "Windows --app requires pythonw.exe in the runtime pack"
                    )
                launcher_source = windowed_runtime
            launcher_source.replace(launcher)
            major, minor = runtime_python_version.split(".")[:2]
            # Every entry is relative to the directory holding the path file,
            # which is now the interpreter's. `pythonXY.zip` and `Lib` are in
            # there with it; the application, its dependencies and the
            # bootstrap are one level up whenever the interpreter is nested.
            if launcher.parent == stage:
                outer, bundle_root = "", "."
            else:
                outer, bundle_root = "..\\", ".."
            isolated_path = (
                f"python{major}{minor}.zip\n"
                "Lib\n"
                f"{outer}site-packages\n"
                f"{outer}app\n"
                f"{bundle_root}\n"
                "import site\n"
            )
            for path_file in (
                *runtime_path_files,
                launcher.with_suffix("._pth"),
            ):
                path_file.write_text(isolated_path, encoding="utf-8", newline="\n")
            (stage / "sitecustomize.py").write_text(
                "from py2bin_bootstrap import main\nmain(from_site=True)\n",
                encoding="utf-8",
                newline="\n",
            )
            if windows_app or publisher is not None:
                install_windows_identity(
                    launcher,
                    name,
                    version="1.0.0.0",
                    icon=icon,
                    publisher=publisher,
                )
            elif icon is not None:
                install_windows_icon(launcher, icon)
        else:
            launcher = stage / f"{name}.bin"
            _shell_launcher(launcher, runtime_relative, runtime_environment)
        cache_bytecode(stage, runtime_python_version)
        if macos_app:
            from .icons import describing

            app_stage = Path(temporary) / output.name
            with describing(publisher):
                if onefile:
                    launcher = _frozen_macos_onefile_app(
                        stage,
                        app_stage,
                        name,
                        launcher,
                        icon,
                        bundle_target,
                    )
                else:
                    launcher = _frozen_macos_app(
                        stage,
                        app_stage,
                        name,
                        launcher,
                        icon,
                        runtime_relative,
                        runtime_environment,
                        bundle_target,
                    )
            app_stage.replace(output)
        elif onefile:
            file_stage = Path(temporary) / output.name
            create_onefile(
                stage,
                file_stage,
                target=bundle_target,
                launcher=launcher,
                icon=icon,
                publisher=publisher,
                windows_windowed=windows_app,
            )
            launcher = file_stage
            file_stage.replace(output)
        else:
            stage.replace(output)

    if macos_app:
        launcher = output / "Contents" / "MacOS" / name
    else:
        launcher_suffix = ".exe" if bundle_target.startswith("windows-") else ".bin"
        launcher = (
            output
            if onefile
            else output / f"{name}{launcher_suffix}"
        )
    files = (
        [output]
        if output.is_file()
        else [path for path in output.rglob("*") if path.is_file()]
    )
    return FreezeResult(
        output,
        launcher,
        len(files),
        sum(path.stat().st_size for path in files),
        tuple(sorted(analysis.distributions, key=str.lower)),
        bundle_target,
        runtime_python_version,
        onefile,
    )
