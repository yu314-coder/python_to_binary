"""A derived object copied into one of its base.

    B b = d;          B b(*(B *)&d);
    b = d;      ->    b = *(B *)&d;

What is copied is the base part of it and nothing else. C has an initialiser
and an assignment for a value of the same type alone, so the part is named.
"""

from __future__ import annotations

from typing import Any

from . import patterns as re

_HEAD = re.compile(r"\b(?:class|struct)\s+([A-Za-z_]\w*)\s*(?:final\s*)?:(?!:)\s*([^;{}()]*)\{")
_DECLARED = re.compile(
    r"(?<=[;{}])(\s*)((?:const\s+)?([A-Za-z_]\w*)\s+[A-Za-z_]\w*)\s*=\s*"
    r"(\*?\s*[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*)\s*;"
)
_ASSIGNED = re.compile(
    r"(?<=[;{}])\s*(\*?\s*[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[\s*\w+\s*\])*)\s*=\s*"
    r"(\*?\s*[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*)\s*;"
)


def named(text: str, F: Any) -> str:
    """The text with the base part of each such object named."""

    code = F._without_literals(text)
    above: "dict[str, set[str]]" = {}
    for head in _HEAD.finditer(code):
        above.setdefault(head.group(1), set()).update(
            one.split()[-1] for one in head.group(2).split(",") if one.split()
        )
    if not above:
        return text
    bases = set().union(*above.values())

    def derives(kind: str, base: str) -> bool:
        ahead, seen = [kind], set()
        while ahead:
            for one in above.get(ahead.pop(), ()):
                if one == base:
                    return True
                if one not in seen:
                    seen.add(one)
                    ahead.append(one)
        return False

    def kind_of(value: str, at: int) -> str:
        read = F._deduced_type(value, text, at) or ""
        return re.sub(r"\b(?:const|volatile|struct)\b|&", " ", read).strip()

    edits: "list[tuple[int, int, str]]" = []
    for found in _DECLARED.finditer(code):
        base, value = found.group(3), found.group(4)
        if base not in bases or not derives(kind_of(value, found.start(2)), base):
            continue
        edits.append((
            found.start(2), found.end(), f"{found.group(2)}({_part(base, value)});"
        ))
    for found in _ASSIGNED.finditer(code):
        value = found.group(2)
        kind = kind_of(value, found.start(1))
        if kind not in above:
            continue
        if "&" in (F._deduced_type(found.group(1), text, found.start(1)) or ""):
            continue  # a reference, whose assignment is read where it is followed
        base = kind_of(found.group(1), found.start(1))
        if base in bases and derives(kind, base):
            edits.append((found.start(2), found.end(2), _part(base, value)))
    for start, end, said in sorted(edits, reverse=True):
        text = text[:start] + said + text[end:]
    return text


def _part(base: str, value: str) -> str:
    """The base part of `value`, as a cast to a reference to it is written."""

    if value.isidentifier():
        return f"(*(({base} *)&{value}))"
    if value.startswith("*"):
        return f"(*(({base} *)({value[1:].strip()})))"
    return f"(*(({base} *)&({value})))"
