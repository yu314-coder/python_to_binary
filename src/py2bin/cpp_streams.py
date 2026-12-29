"""Streams that are the streams they derive from.

Every stream class is one of its own on the first reading, which is the
faster code and enough for a program that writes to each by its name. One
that hands an `ostringstream` to a function taking an `ostream &` - the way
any `operator<<` of the program's own is written - needs the classes C++
has: what is written or read goes through a function the class it really is
gives. Used only for a program refused as it was written.
"""

from __future__ import annotations


def _once(text: str, was: str, now: str) -> str:
    if text.count(was) != 1:
        raise ValueError(f"the stream header has changed: {was[:60]!r}")
    return text.replace(was, now)


#: What each side answers about itself.
_HOW_IT_IS = """    virtual int __failed() const { return 0; }
    virtual void __no_longer_failed() { }
    bool good() const { return __failed() == 0; }
    bool fail() const { return __failed() != 0; }
    bool bad() const { return __failed() != 0; }
    bool eof() const { return false; }
    void clear() { __no_longer_failed(); }
    explicit operator bool() const { return __failed() == 0; }
    bool operator!() const { return __failed() != 0; }
"""

#: Where a class is both sides, the names both have.
_OF_BOTH = """    bool good() { return istream::good(); }
    bool fail() { return istream::fail(); }
    bool bad() { return istream::bad(); }
    bool eof() { return istream::eof(); }
    void clear() { istream::clear(); }
    int __failed() const { return __fail != 0; }
    void __no_longer_failed() { istream::clear(); }
    explicit operator bool() { return __fail == 0; }
    bool operator!() { return __fail != 0; }
    int flags() { return ostream::flags(); }
    int flags(int __f) { istream::flags(__f); return ostream::flags(__f); }
    int setf(int __f) { istream::setf(__f); return ostream::setf(__f); }
    int setf(int __f, int __mask) { istream::setf(__f, __mask); return ostream::setf(__f, __mask); }
    void unsetf(int __mask) { istream::unsetf(__mask); ostream::unsetf(__mask); }
"""


def _of_the_screen(text: str, F) -> str:
    text = _once(text, "    void __put(const char *__s, long __n) {\n        long __i = 0;",
                 "    virtual ~ostream() { }\n"
                 "    virtual void __put(const char *__s, long __n) {\n        long __i = 0;")
    text = _once(text, "    ostream &write(const char *__s, long __n) {\n        long __i = 0;\n",
                 "    ostream &write(const char *__s, long __n) {\n        long __i = 0;\n"
                 "        if (__stream == 0) { __put(__s, __n); return *this; }\n")
    begins = text.index("    bool good() const { return true; }")
    last = "    void clear() { }\n"
    text = text[:begins] + _HOW_IT_IS + text[text.index(last, begins) + len(last):]
    text = _once(
        text,
        F._reads("istream", "__py2bin_in_peek()", "__py2bin_in_take()", "__py2bin_in_back()"),
        "    virtual ~istream() { }\n"
        "    virtual int __ahead() { return __py2bin_in_peek(); }\n"
        "    virtual int __next() { return __py2bin_in_take(); }\n"
        "    virtual int __return_one() { return __py2bin_in_back(); }\n"
        + F._reads("istream", "__ahead()", "__next()", "__return_one()"),
    )
    return text


def _without_state(text: str) -> str:
    """The file's state less what the reading side holds already."""

    for one in ("    int __eof = 0;\n", "    int __fail = 0;\n", "    long __count = 0;\n"):
        text = _once(text, one, "")
    return text


def _built(text: str, name: str, base: str) -> str:
    """Each constructor of `name`, building what it derives from first."""

    lines = []
    for line in text.split("\n"):
        head = line.strip()
        if head.startswith(f"{name}(") and "{" in head:
            opened = line.index("{")
            line = f"{line[:opened]}: {base} {line[opened:]}"
        lines.append(line)
    return "\n".join(lines)


def _of_files(text: str, F) -> str:
    # A stream written to has a `__fill` too, which is what it pads with.
    text = text.replace("__fill()", "__filled_ahead()")
    reads = lambda name: F._reads(name, "__ahead()", "__next()", "__return_one()")
    into = text.index("class ofstream {")
    held = text.index("class istreambuf_iterator {")
    both = text.index("class fstream {")
    reading, writing, walked, last = text[:into], text[into:held], text[held:both], text[both:]
    reading = _once(reading, "class ifstream {", "class ifstream : public istream {")
    reading = _once(reading, F._FILE_STATE, _without_state(F._FILE_STATE))
    reading = _once(reading, "    int __flags = 4096;\n    int __width = 0;\n", "")
    reading = _once(reading, reads("ifstream") + F._STREAM_FLAGS, "")
    reading = _once(reading, "int getline(ifstream &in, string &out) { return in.__line(out, '\\n'); }\n", "")
    reading = _once(
        reading, "int getline(ifstream &in, string &out, char stop) { return in.__line(out, stop); }\n", ""
    )
    writing = _once(writing, "class ofstream {", "class ofstream : public ostream {")
    writing = _once(writing, F._writes("ofstream"), "")
    writing = _once(
        writing, "    bool eof() { return 0; }\n",
        "    bool eof() { return 0; }\n    int __failed() const { return __fail != 0; }\n"
        "    void __no_longer_failed() { __fail = 0; }\n",
    )
    walked = walked.replace("ifstream", "istream")
    last = _once(last, "class fstream {", "class fstream : public istream, public ostream {")
    last = _once(last, F._FILE_STATE, _without_state(F._FILE_STATE))
    last = _once(last, reads("fstream"), _OF_BOTH)
    last = _once(last, F._writes("fstream"), "")
    last = _once(last, "int getline(fstream &in, string &out) { return in.__line(out, '\\n'); }\n", "")
    last = _once(
        last, "int getline(fstream &in, string &out, char stop) { return in.__line(out, stop); }\n", ""
    )
    return (
        _built(reading, "ifstream", "istream()") + _built(writing, "ofstream", "ostream(0)")
        + walked + _built(last, "fstream", "istream(), ostream(0)")
    )


def _of_strings(text: str, F) -> str:
    text = _once(text, "#include <__py2bin_ios>\n", "#include <__py2bin_ios>\n#include <iostream>\n")
    text = _once(text, "class ostringstream {", "class ostringstream : public ostream {")
    text = _once(text, F._writes("ostringstream"), "")
    reads = F._reads("@NAME@", "__ahead()", "__next()", "__return_one()")
    for name in ("istringstream", "stringstream"):
        both = name == "stringstream"
        was = F._READ_WRITE_STREAM.replace("@NAME@", name)
        now = _once(F._READ_WRITE_STREAM, reads, _OF_BOTH if both else "")
        now = _once(now, F._STREAM_WRITES, "")
        now = now[: now.index("int getline(@NAME@ &in")]
        for one in ("    int __eof = 0;\n", "    int __fail = 0;\n", "    long __count = 0;\n"):
            now = _once(now, one, "")
        now = _once(
            now, "class @NAME@ {",
            "class @NAME@ : public istream, public ostream {" if both else "class @NAME@ : public istream {",
        )
        now = _built(
            now.replace("@NAME@", name), name, "istream(), ostream(0)" if both else "istream()"
        )
        text = _once(text, was, now)
    return _built(text, "ostringstream", "ostream(0)")


def deriving(named: str, supplied: str, F) -> str:
    """The header `named` with the streams in it derived as C++ has them."""

    made = {"iostream": _of_the_screen, "fstream": _of_files, "sstream": _of_strings}.get(named)
    return supplied if made is None else made(supplied, F)
