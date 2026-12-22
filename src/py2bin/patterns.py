"""`re`, remembering more patterns than `re` does.

The C++ front end asks about names, and spells a pattern for each: a unit
with a few hundred functions has a few thousand of them, asked over and over.
`re` keeps 512, so past that nearly every question compiled its pattern again
and a fifth of a translation was spent parsing regular expressions. Only the
calls that take a pattern are here; everything else is `re`'s own.
"""

from __future__ import annotations

import re as _re
from re import DOTALL, M, MULTILINE, Match, Pattern, S, VERBOSE, X, error, escape

__all__ = [
    "DOTALL", "M", "MULTILINE", "Match", "Pattern", "S", "VERBOSE", "X",
    "before", "compile", "error", "escape", "findall", "finditer", "fullmatch", "match",
    "search", "split", "sub", "subn",
]

#: Let go of all at once when full, which is cheap and hardly ever happens.
_KEPT = 40000
_seen: "dict[tuple[object, int], Pattern[str]]" = {}


def compile(pattern, flags=0):
    key = (pattern, int(flags))
    found = _seen.get(key)
    if found is None:
        found = _re.compile(pattern, flags)
        if len(_seen) >= _KEPT:
            _seen.clear()
        _seen[key] = found
    return found


def search(pattern, string, flags=0):
    return compile(pattern, flags).search(string)


def match(pattern, string, flags=0):
    return compile(pattern, flags).match(string)


def fullmatch(pattern, string, flags=0):
    return compile(pattern, flags).fullmatch(string)


def findall(pattern, string, flags=0):
    return compile(pattern, flags).findall(string)


def finditer(pattern, string, flags=0):
    return compile(pattern, flags).finditer(string)


def split(pattern, string, maxsplit=0, flags=0):
    return compile(pattern, flags).split(string, maxsplit)


def sub(pattern, repl, string, count=0, flags=0):
    return compile(pattern, flags).sub(repl, string, count)


def subn(pattern, repl, string, count=0, flags=0):
    return compile(pattern, flags).subn(repl, string, count)


#: More than any word a program writes, and little enough to look through.
_A_FEW_WORDS = 300


def before(pattern, text, at):
    """`search(pattern, text[:at])` for a pattern that ends in `$`.

    For one that matches a word or two and no more: only the end of the text
    is looked at. A search from the start tries every word of the file ahead
    of `at` to learn what the last one is, and it is asked at every call.
    """

    if at < 0:
        at = max(0, at + len(text))
    at = min(at, len(text))
    end = at
    while end > 0 and text[end - 1].isspace():
        end -= 1
    begin = max(0, end - _A_FEW_WORDS)
    while begin > 0 and not text[begin - 1].isspace():
        begin -= 1  # not into the middle of a word
    return compile(pattern).search(text, begin, at)
