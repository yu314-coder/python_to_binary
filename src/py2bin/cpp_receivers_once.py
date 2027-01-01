"""A virtual call whose receiver does something, worked out once.

    next()->speak(3);

A virtual call reads the function out of the object's table and hands it the
object, so its receiver stands in the C twice:

    ((void (*)(struct Animal *, int))((next())->__vptr[0]))(next(), 3);

Of a name that says the same thing twice. Of a call, it ran `next` two times,
and spoke with the table of one animal and the voice of another. So where the
receiver does anything, the table is read from what is handed over -

    ((void (*)(struct Animal *, int))(((struct Animal *)__py2bin_receiver())->__vptr[0]))(next(), 3);

- which every pass reads as the virtual call it is, and at the end becomes a
function that is given the receiver once:

    __py2bin_virtual_1(next(), 3);
"""

from __future__ import annotations

from typing import Any

from . import patterns as re

MARK = "__py2bin_receiver()"

_DOES = re.compile(r"[\w)\]]\s*\(|\+\+|--|(?<![=!<>])=(?!=)|\?|__py2bin_value_")
_NAME = "__py2bin_virtual_"


def does_something(receiver: str) -> bool:
    """Whether working out `receiver` twice could differ from once."""

    return _DOES.search(receiver) is not None


def as_functions(text: str, F: Any) -> str:
    """The marked calls as calls of functions, and the functions."""

    if MARK not in text:
        return text
    code = F._without_literals(text)
    names: "dict[str, str]" = {}
    changes: "list[tuple[int, int, str]]" = []
    for cast in F._A_DISPATCH_CAST.finditer(code):
        whole = F._closing_paren(code, cast.start())
        shut = F._closing_paren(code, cast.end() - 1)
        if whole < 0 or shut < 0 or MARK not in code[shut:whole]:
            continue
        called = code[cast.start(): whole + 1]
        if called not in names:
            names[called] = f"{_NAME}{len(names) + 1}"
            answers = re.match(r"\(\(\s*([^()]*?)\(\s*(?:__stdcall\s*)?\*", called).group(1).strip()
            taken = [one.strip() for one in F._split_arguments(code[cast.end(): shut])]
            given = [f"__a{index}" for index in range(len(taken))]
            declared = ", ".join(
                re.sub(r"\(\s*\*\s*\)", f"(*{name})", one, count=1) if re.search(r"\(\s*\*\s*\)", one)
                else f"{one} {name}"
                for one, name in zip(taken, given)
            )
            changes.append((
                _item_begins(code, cast.start()), -1,
                f"static {answers} {names[called]}({declared}) {{ "
                f"{'' if answers == 'void' else 'return '}"
                f"{called.replace(MARK, given[0])}({', '.join(given)}); }}\n",
            ))
        changes.append((cast.start(), whole + 1, names[called]))
    for begins, ends, said in sorted(changes, key=lambda one: one[:2], reverse=True):
        text = text[:begins] + said + text[begins if ends < 0 else ends:]
    return text


def _item_begins(code: str, at: int) -> int:
    """Where the function `at` is inside of begins."""

    depth, begins = 0, 0
    for brace in re.finditer(r"[{};]|^[ \t]*#[^\n]*\n", code[:at], re.M):
        one = brace.group()
        if one == "{":
            depth += 1
        elif one == "}":
            depth -= 1
        if depth == 0 and one != "{":
            begins = brace.end()
    return begins
