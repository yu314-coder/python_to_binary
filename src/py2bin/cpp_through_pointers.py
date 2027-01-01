"""Exceptions leaving a function called through a pointer to it.

    void (*steps[])() = {load, save};
    try { steps[1](); } catch (const Error &e) { ... }

A call that can throw is followed by a test for an exception in flight, and
the calls were found by the name of the function. Through a pointer the name
is the pointer's, so nothing was tested: the program went on as though the
function had come back. Here every way of calling through one is found - the
pointer itself, a member, an element, `(*f)(x)`, and what a function answered.
"""

from typing import Any

from . import patterns as re

#: Names declared as a pointer to a function, the names of types that are one,
#: and the functions that answer one. Empty where no function that can throw
#: is used other than by calling it: nothing a pointer reaches throws then.
_NAMES: "set[str]" = set()
_TYPES: "set[str]" = set()
_ANSWERING: "set[str]" = set()

_NAMED_TYPE = re.compile(
    r"\btypedef\b[^;{}()]*\(\s*\*\s*([A-Za-z_]\w*)\s*\)\s*\("
    r"|\busing\s+([A-Za-z_]\w*)\s*=\s*[^;{}()]*\(\s*\*\s*\)\s*\("
    r"|\btypedef\s+[^;{}()]*?([A-Za-z_]\w*)\s*\([^;{}()]*\)\s*;"
)
_DECLARED = re.compile(
    r"([A-Za-z_]\w*|[*&>])\s*\(\s*[*&]\s*(?:const\s+)?([A-Za-z_]\w*)\s*(?:\[[^\[\]]*\]\s*)*\)\s*\("
)
_NO_TYPE = {"return", "throw", "else", "do", "case", "if", "while", "for", "switch", "sizeof", "delete"}


def read(text: str, throwing: "set[str]", frontend: Any) -> None:
    """Note what is a pointer to a function, where one can reach a throw."""

    forget()
    code = frontend._without_literals(text)
    free = {name for name in throwing if name.isidentifier() and name not in frontend._BUILDS_THAT_THROW}
    if not free or re.search(r"\(\s*\*", code) is None:
        return
    spelled = "|".join(sorted(map(re.escape, free), key=len, reverse=True))
    if re.search(rf"(?<![\w.>~])(?:{spelled})\b(?!\s*[(:{{<\w*&]|\s*;)|(?:[=&(,{{?:]|\breturn\b)\s*(?:\w+\s*::\s*)?(?:{spelled})\s*;", code) is None:
        return
    _UNIT[0] = text
    _TYPES.update(next(one for one in found.groups() if one) for found in _NAMED_TYPE.finditer(code))
    for found in _DECLARED.finditer(code):
        if found.group(1) not in _NO_TYPE and found.group(2) not in _TYPES:
            _NAMES.add(found.group(2))
    while _TYPES:
        more = {
            one.group(1) for one in re.finditer(
                rf"\btypedef\s+(?:{'|'.join(map(re.escape, _TYPES))})\s+([A-Za-z_]\w*)\s*;", code
            )
        } - _TYPES
        if not more:
            break
        _TYPES.update(more)
    if not _TYPES:
        return
    defined = {name for _match, _closing, name, _returns in frontend._every_body(text)}
    for found in re.finditer(
        rf"(?<![\w.>])(?:{'|'.join(map(re.escape, _TYPES))})(?:\s+const\b)?[\s*&]+(?:const\s+)?"
        r"([A-Za-z_]\w*)\s*([;=,)\[{(:])", code,
    ):
        if found.group(2) == "(" and found.group(1) in defined:
            _ANSWERING.add(found.group(1))
        elif found.group(1) not in _TYPES:
            # `typedef Fn Step;` gives the type another name.
            _NAMES.add(found.group(1))


#: The unit last read.
_UNIT = [""]


def forget() -> None:
    _NAMES.clear()
    _TYPES.clear()
    _ANSWERING.clear()
    _UNIT[0] = ""


def _opening(text: str) -> int:
    """Where the bracket that ends the text was opened, or -1."""

    depth = 0
    for at in range(len(text) - 1, -1, -1):
        if text[at] in ")]":
            depth += 1
        elif text[at] in "([":
            depth -= 1
            if depth == 0:
                return at
    return -1


def _is_one(callee: str, frontend: Any) -> bool:
    """Whether what stands in front of the parentheses is such a pointer."""

    callee = callee.strip()
    while True:
        if callee.startswith("(") and frontend._closing_paren(callee, 0) == len(callee) - 1:
            callee = callee[1:-1].strip()
        elif callee.startswith("*"):
            callee = callee[1:].strip()
        elif callee.endswith("]"):
            opened = _opening(callee)
            if opened <= 0:
                return False
            callee = callee[:opened].rstrip()
        else:
            break
    if callee.endswith(")"):
        opened = _opening(callee)
        named = re.search(r"([A-Za-z_]\w*)\s*$", callee[:opened]) if opened > 0 else None
        return named is not None and named.group(1) in _ANSWERING
    named = re.search(r"([A-Za-z_]\w*)$", callee)
    return named is not None and named.group(1) in _NAMES and re.match(r"[A-Za-z_(*]", callee) is not None


def calls(statement: str, code: str, frontend: Any) -> "list[str]":
    """Each call through a pointer in a statement, outermost first."""

    if not (_NAMES or _ANSWERING):
        return []
    found: "list[str]" = []
    reach = 0
    for one in re.finditer(r"([\w)\]])\s*\(", code):
        if one.end() - 1 < reach:
            continue
        opening = one.end() - 1
        if one.group(1) in ")]":
            begins = frontend._receiver_begins(code, opening)
        else:
            path = re.before(
                r"(?:[A-Za-z_]\w*\s*(?:\[[^\[\]]*\]\s*)*(?:\.|->|::)\s*)*[A-Za-z_]\w*\s*$", code, opening
            )
            if path is None:
                continue
            begins = path.start()
            if begins and code[begins - 1] in ".>" and code[: begins].endswith((".", "->")):
                begins = frontend._receiver_begins(code, opening)
        callee = code[begins:opening]
        if not _is_one(callee, frontend):
            continue
        # `Fn f(load);` declares one.
        ahead = re.sub(r"(?:[\s*&]|\bconst\b)+$", "", code[:begins])
        word = re.search(r"([A-Za-z_]\w*)$", ahead)
        if word is not None and word.group(1) in _TYPES:
            continue
        # And `Celsius c(9);` an object, whatever else is called `c`.
        word = re.search(r"([A-Za-z_]\w*)\s+$", code[:begins])
        if word is not None and word.group(1) not in _NO_TYPE:
            continue
        closes = frontend._closing_paren(code, opening)
        if closes < 0:
            continue
        found.append(statement[begins: closes + 1])
        reach = closes + 1
    return found


def made_through_one(call: str, frontend: Any) -> bool:
    """Whether the whole of a call is one through a pointer."""

    if not (_NAMES or _ANSWERING):
        return False
    code = frontend._without_literals(call)
    found = calls(call, code, frontend)
    return bool(found) and found[0].strip() == call.strip()


def answers(call: str, scope: str, frontend: Any) -> "str | None":
    """What a call through a pointer answers, read off how it was declared."""

    return _answers(call, scope, frontend) or (
        # Declared outside of what is being read, as what a lambda captured is.
        _answers(call, _UNIT[0], frontend) if _UNIT[0] else None
    )


def _answers(call: str, scope: str, frontend: Any) -> "str | None":

    code = frontend._without_literals(call).rstrip()
    names = re.findall(r"[A-Za-z_]\w*", re.sub(r"\[[^\[\]]*\]", " ", code[: _opening(code)]))
    wanted = [one for one in names if one in _NAMES or one in _ANSWERING]
    if not wanted:
        return None
    text = frontend._without_literals(scope)
    name = re.escape(wanted[-1])
    said = list(re.finditer(
        rf"((?:\bconst\s+)?[A-Za-z_]\w*(?:\s*<[^;{{}}()=]*>)?(?:\s*[*&])*)\s*"
        rf"\(\s*[*&]\s*(?:const\s+)?{name}\s*(?:\[[^\[\]]*\]\s*)*\)\s*\(", text,
    ))
    said = [one for one in said if one.group(1).split()[-1] not in _NO_TYPE]
    typed = list(re.finditer(
        rf"(?<![\w.>])({'|'.join(map(re.escape, _TYPES))})(?:\s+const\b)?[\s*&]+(?:const\s+)?{name}\s*[;=,)\[{{(:]", text,
    )) if _TYPES else []
    if typed and (not said or typed[-1].start() > said[-1].start()):
        kind = re.escape(typed[-1].group(1))
        for _step in range(8):
            again = re.search(rf"\btypedef\s+([A-Za-z_]\w*)\s+{kind}\s*;", text)
            if again is None:
                break
            kind = re.escape(again.group(1))
        told = re.search(
            rf"\btypedef\s+([^;{{}}()]*?)\s*(?:\(\s*\*\s*{kind}\s*\)|\b{kind})\s*\("
            rf"|\busing\s+{kind}\s*=\s*([^;{{}}()]*?)\s*\(\s*\*\s*\)", text,
        )
        return (told.group(1) or told.group(2)).strip() if told is not None else None
    return said[-1].group(1).strip() if said else None
