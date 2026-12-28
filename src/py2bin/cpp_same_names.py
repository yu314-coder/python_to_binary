"""A reference given a name that its function also gives something else.

    for (int x = 0; x < 2; x++) show(x);
    int &x = p.x;

C has no reference: `x` is a pointer below its declaration, and each use of it
is what that reaches. The loop's `x` is a number of its own, and so is one a
block inside declares. Told apart by where each stands, every pass after this
would have to look; so the reference is given a name nothing else there has.
"""

from __future__ import annotations

import bisect

from . import patterns as re

_TYPE = (
    r"(?:(?:const|volatile|static|unsigned|signed|long|short|struct|register)\s+)*"
    r"[A-Za-z_][\w:]*(?:\s*<(?:[^<>;{}()]|<(?:[^<>;{}()]|<[^<>;{}()]*>)*>)*>)?"
)
_NOT_TYPES = frozenset(
    "return delete throw case else goto new using typedef namespace break continue "
    "co_return sizeof operator public private protected template".split()
)
_A_REFERENCE = re.compile(
    rf"(?:(?<=[;{{}}(,])|(?<=\)))\s*({_TYPE})(?:\s+const)?\s*(?:\*\s*(?:const\s*)?)?&&?\s*"
    r"(?:([A-Za-z_]\w*)\s*(?==(?!=)|:(?!:)|[,){(])|\[([\w\s,]+)\]\s*(?=[=:{(]))"
)


class _Braces:
    """The braces of a text, read once: which are around a place."""

    def __init__(self, bare: str):
        self.opens: "list[int]" = []
        self.shuts: "dict[int, int]" = {}
        self.outer: "dict[int, int]" = {}
        waiting: "list[int]" = []
        for one in re.finditer(r"[{}]", bare):
            if one.group() == "{":
                self.outer[one.start()] = waiting[-1] if waiting else -1
                waiting.append(one.start())
                self.opens.append(one.start())
            elif waiting:
                self.shuts[waiting.pop()] = one.start() + 1

    def around(self, at: int) -> int:
        index = bisect.bisect_left(self.opens, at) - 1
        opened = self.opens[index] if index >= 0 else -1
        while opened >= 0 and self.shuts.get(opened, 1 << 60) <= at:
            opened = self.outer[opened]
        return opened

    def end(self, opened: int) -> int:
        return self.shuts.get(opened, -1)


def told_apart(text: str, F) -> str:
    if "&" not in text:
        return text
    at, counter = 0, 0
    bare = F._without_literals(text)
    braces = _Braces(bare)
    while True:
        found = _A_REFERENCE.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if found.group(1).split()[0] in _NOT_TYPES:
            continue
        around = _function_around(bare, found, F, braces)
        if around is None:
            continue
        begins, body, ends = around
        region = _where_it_is_seen(bare, found, body, ends, F, braces)
        if region is None:
            continue
        names = [found.group(2)] if found.group(2) else [
            one.strip() for one in found.group(3).split(",") if one.strip()
        ]
        for name in names:
            own = re.compile(rf"\b{name}\b").search(bare, found.start(2) if found.group(2) else found.start(3))
            if own is None:
                continue
            others = [
                one for one in _declared(bare, name, begins, ends, F, braces) if one[0] != own.start()
            ]
            if not others:
                continue
            counter += 1
            fresh = f"{name}__again{counter}"
            while re.search(rf"\b{fresh}\b", bare):
                counter += 1
                fresh = f"{name}__again{counter}"
            hidden = [
                (start, stop) for start, stop in others
                if region[0] <= start < region[1] and start > own.start()
            ]
            pieces, last = [], 0
            spots = [own.start()] + [
                one.start() for one in re.compile(
                    rf"(?<![\w.])(?<!->)(?<!::){name}\b(?!\s*::)"
                ).finditer(bare, region[0], region[1])
                if one.start() != own.start()
            ]
            for spot in sorted(set(spots)):
                if any(start <= spot < stop for start, stop in hidden):
                    continue
                pieces.append(text[last: spot])
                pieces.append(fresh)
                last = spot + len(name)
            text = "".join(pieces) + text[last:]
            bare = F._without_literals(text)
            braces = _Braces(bare)
            grown = (len(fresh) - len(name)) * len(set(spots))
            ends += grown
            region = (region[0], region[1] + grown)
            around = _function_around(bare, _Spot(own.start()), F, braces)
            if around is None:
                break
            begins, body, ends = around


class _Spot:
    def __init__(self, at: int):
        self.at = at

    def start(self, _group: int = 0) -> int:
        return self.at


def _function_around(bare: str, found, F, braces) -> "tuple[int, int, int] | None":
    """Where the function this stands in, or is a parameter of, begins; where
    its body does; and where that ends."""

    at = found.start()
    outermost = -1
    inside = at
    while True:
        opened = braces.around(inside)
        if opened < 0:
            break
        ahead = bare[max(0, opened - 400): opened].rstrip()
        ahead = ahead[max(ahead.rfind(one) for one in ";{}") + 1:]
        if re.search(r"\b(?:class|struct|union|namespace|enum|extern)\b[^()]*$", ahead):
            break
        outermost = opened
        inside = opened
    if outermost >= 0:
        begins = max(bare.rfind(one, 0, outermost) for one in ";{}") + 1
        return begins, outermost, braces.end(outermost)
    # A parameter, in the head of a function that is defined there.
    depth, index = 0, at - 1
    while index >= 0:
        if bare[index] in ")]":
            depth += 1
        elif bare[index] in "([":
            if depth == 0:
                break
            depth -= 1
        elif bare[index] in ";{}":
            return None
        index -= 1
    if index < 0 or bare[index] != "(":
        return None
    shut = F._closing_paren(bare, index)
    if shut < 0:
        return None
    from .cpp_plainer import _where_the_body_opens

    body = _where_the_body_opens(bare, shut + 1, F)
    return None if body < 0 else (index, body, F._matching(bare, body))


def _where_it_is_seen(bare: str, found, body: int, ends: int, F, braces) -> "tuple[int, int] | None":
    """From the declaration to where the last use of it can be."""

    at = found.start()
    if at < body:
        return found.start(), ends
    depth, index = 0, at - 1
    while index > body and bare[index] not in "{};":
        if bare[index] in ")]":
            depth += 1
        elif bare[index] in "([":
            if depth == 0:
                break
            depth -= 1
        index -= 1
    if bare[index] == "(":
        shut = F._closing_paren(bare, index)
        if shut < 0:
            return None
        after = _the_statement_after(bare, shut + 1, F)
        if re.search(r"\b(?:for|if|while|switch|catch)\s*$", bare[max(0, index - 20): index]):
            return found.start(), after
        # What a lambda takes.
        opens = re.compile(r"\s*(?:mutable\b\s*|noexcept\b\s*)*(?:->[^;{}]*)?\{").match(bare, shut + 1)
        return None if opens is None else (found.start(), F._matching(bare, opens.end() - 1))
    opened = braces.around(at)
    if opened < 0:
        return None
    # In the head of a `for` whose first part ended already: `for (;; )`.
    return found.start(), braces.end(opened)


def _the_statement_after(bare: str, at: int, F) -> int:
    while at < len(bare) and bare[at] in " \t\r\n":
        at += 1
    if bare[at: at + 1] == "{":
        return F._matching(bare, at)
    nested = re.compile(r"(?:for|if|while|switch)\s*(\()").match(bare, at)
    if nested is not None:
        shut = F._closing_paren(bare, nested.start(1))
        ends = _the_statement_after(bare, shut + 1, F) if shut >= 0 else at
        more = re.compile(r"\s*else\b").match(bare, ends)
        return _the_statement_after(bare, more.end(), F) if more is not None else ends
    depth = 0
    for index in range(at, len(bare)):
        depth += (bare[index] in "([{") - (bare[index] in ")]}")
        if bare[index] == ";" and depth <= 0:
            return index + 1
    return len(bare)


def _declared(bare: str, name: str, begins: int, ends: int, F, braces) -> "list[tuple[int, int]]":
    """Each declaration of `name` in a function, and where what it names ends."""

    out = []
    for one in re.compile(
        rf"(?:(?<=[;{{}}(,])|(?<=\)))\s*({_TYPE})(?:\s+const)?(?:\s*[*&]+\s*(?:const\s*)?|\s+)"
        rf"(?:[A-Za-z_]\w*\s*(?:=[^;(){{}}]*)?,\s*[*&]*\s*)*({name})\s*(?==(?!=)|:(?!:)|[;,)({{\[])"
        rf"|\bauto\s*&*\s*\[[\w\s,]*?\b({name})\b[\w\s,]*\]"
    ).finditer(bare, begins, ends):
        if one.group(1) and one.group(1).split()[0] in _NOT_TYPES:
            continue
        at = one.start(2) if one.group(2) else one.start(3)
        depth, index = 0, one.start() - 1
        while index > begins and bare[index] not in "{}":
            if bare[index] in ")]":
                depth += 1
            elif bare[index] in "([":
                if depth == 0:
                    break
                depth -= 1
            elif bare[index] == ";" and depth == 0:
                break
            index -= 1
        if bare[index] == "(":
            if not re.search(r"(?:\b(?:for|if|while|switch|catch)|\])\s*$", bare[max(0, index - 20): index]) and (
                index != begins
            ):
                continue  # an argument, and not a declaration
            shut = F._closing_paren(bare, index)
            out.append((at, _the_statement_after(bare, shut + 1, F) if shut >= 0 else ends))
            continue
        opened = braces.around(at)
        out.append((at, braces.end(opened) if opened >= 0 else ends))
    return out
