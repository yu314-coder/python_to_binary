"""An object whose members need their constructors, and that got a C list instead.

`Cache c{2};` gives the first member its value and builds the rest from
nothing. Each pass that builds such an object one member at a time gives up on
shapes it cannot read, and what is left is C's own `Cache c = {2};`, which
zeroes the map in it and runs no constructor; and `Item q = {1, made};` copies
an object as it lies, so that two of them own what one did. Both compile, and
the program goes wrong later, so the finished unit is read once more for them.

A list that gives every member of a plain aggregate its value is C's as much
as C++'s, and is left.
"""

from __future__ import annotations

import re

_A_LIST_GIVEN = re.compile(
    r"(?<![\w.>])(?:struct\s+)?([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)=\s*\{"
)


def _kind(spelled: str) -> str:
    return re.sub(r"\b(?:const|volatile|struct)\b", " ", spelled).strip()


def _constructors(held) -> list:
    return [one for one in held.methods if one.name == ""]


def _owns(kind: str, classes, F) -> bool:
    """Whether a copy of one as it lies is not a copy of it."""

    return kind in F._owning_classes(classes)


def _in_a_list(kind: str, inside: str, classes, F) -> "str | None":
    """The first member of a `kind` that the values in a list leave unbuilt."""

    values = [one.strip() for one in F._split_arguments(inside) if one.strip()]
    for index, member in enumerate(classes[kind].members):
        if member.reference:
            continue
        held = _kind(member.ctype)
        if held not in classes or not (
            _constructors(classes[held]) or _owns(held, classes, F)
        ):
            continue
        if index >= len(values):
            return member.name if _constructors(classes[held]) else None
        if member.array:
            if not values[index].startswith("{"):
                return member.name
            row = F._split_arguments(values[index][1:-1])
        else:
            row = [values[index]]
        for value in row:
            if _a_value(held, value.strip(), classes, F) is not None:
                return member.name
    return None


def _a_value(kind: str, value: str, classes, F) -> "str | None":
    """What goes wrong where one value of a list is for an object of `kind`."""

    if not value.startswith("{"):
        return kind if _owns(kind, classes, F) else None
    if not value[1:-1].strip():
        return kind if _constructors(classes[kind]) else None
    if any(F._arity(one.parameters) > 0 for one in _constructors(classes[kind])):
        return kind
    return _in_a_list(kind, value[1:-1], classes, F)


def first(whole: str, classes, F) -> "tuple[str, str, str] | None":
    """The class, the object and the member of the first one left unbuilt."""

    wanted = {
        name for name, held in classes.items()
        if any(not one.reference and _kind(one.ctype) in classes for one in held.members)
    }
    if not wanted:
        return None
    bare = F._without_literals(whole)
    for found in _A_LIST_GIVEN.finditer(bare):
        kind, name, bounds = found.groups()
        if kind not in wanted:
            continue
        shut = F._matching(bare, found.end() - 1)
        inside = whole[found.end(): shut - 1]
        if bounds:
            member = next(
                (kind for value in F._split_arguments(inside)
                 if value.strip() and _a_value(kind, value.strip(), classes, F)), None,
            )
        else:
            member = _in_a_list(kind, inside, classes, F)
        if member is None:
            continue
        # Built by a constructor of its own, or member by member, after all.
        after = bare[shut: shut + 4000]
        if re.search(
            rf"__(?:ctor|place)(?:__\w+)?\([^;]{{0,80}}&\(?{re.escape(name)}"
            rf"(?:\s*[,)]|(?:\[[^\]]*\])?\.{re.escape(member)}\b)", after,
        ):
            continue
        return kind, name, member
    return None
