"""`std::forward`, told apart by what the call was given.

`template <class T> void pass(T &&t) { take(std::forward<T>(t)); }` hands on
an object with a name as one, a const one as const, and one made for the call
as free to take from. The template is one function here, written for a `T`
that says none of that. So it is written once more for each way it is called:
`pass__fwd_r` has `std::move(t)` where the first has `std::forward<T>(t)`, and
`pass__fwd_c` takes a `const T &`.
"""

from __future__ import annotations

import re

#: What tells one written for a call from the one the program wrote.
_MARK = "__fwd_"

_A_TEMPLATE = re.compile(r"(?<![.\w>])template\s*<")


class _Forwards:
    """A function template that forwards: its place, and what it takes."""

    def __init__(self, name, start, named, opened, shut, end, places):
        self.name, self.start, self.named = name, start, named
        self.opened, self.shut, self.end = opened, shut, end
        #: The index of each parameter forwarded, with its type and its name.
        self.places = places


def _angles_after(bare: str, at: int) -> int:
    depth = 0
    for index in range(at, len(bare)):
        if bare[index] == "<":
            depth += 1
        elif bare[index] == ">" and bare[index - 1] != "-":
            depth -= 1
            if depth == 0:
                return index + 1
        elif bare[index] in ";{}":
            break
    return -1


def _those_that_forward(F, text: str, bare: str) -> "list[_Forwards]":
    found = []
    for clause in _A_TEMPLATE.finditer(bare):
        begins = _angles_after(bare, clause.end() - 1)
        if begins < 0:
            continue
        head = re.compile(r"[^;{}()=]*?([A-Za-z_]\w*)\s*(\()").match(bare, begins)
        if head is None or head.group(1) in ("operator", "decltype", "if", "while"):
            continue
        shut = F._closing_paren(bare, head.start(2))
        if shut < 0:
            continue
        opens = re.compile(r"[^;{}=]*(\{)").match(bare, shut + 1)
        if opens is None:
            continue
        try:
            end = F._matching(bare, opens.start(1))
        except ValueError:
            continue
        body = bare[opens.start(1): end]
        types = re.findall(r"\b(?:typename|class)\s+([A-Za-z_]\w*)", bare[clause.end(): begins])
        places = []
        for index, one in enumerate(F._split_arguments(bare[head.end(): shut])):
            taken = re.fullmatch(r"\s*([A-Za-z_]\w*)\s*&&\s*([A-Za-z_]\w*)\s*", one)
            if taken is None or taken.group(1) not in types:
                continue
            if _handed_on(taken.group(2)).search(body):
                places.append((index, taken.group(1), taken.group(2)))
        if places:
            found.append(_Forwards(
                head.group(1), clause.start(), head.start(1), head.start(2), shut, end, places
            ))
    return found


def _handed_on(name: str) -> "re.Pattern[str]":
    return re.compile(
        r"(?<![.\w>:])(?:std\s*::\s*)?forward\s*<\s*(?:decltype\s*\(\s*\w+\s*\)|\w+)\s*(?:&&)?\s*>"
        rf"\s*\(\s*{re.escape(name)}\s*\)"
    )


def _given_as(F, value: str, text: str, at: int) -> str:
    """`l`, `c` or `r`: an object with a name, a const one, or one made here."""

    spelled = value.strip()
    while spelled.startswith("(") and F._closing_paren(spelled, 0) == len(spelled) - 1:
        spelled = spelled[1:-1].strip()
    if re.match(r"(?:std\s*::\s*)?move\s*\(", spelled):
        inside = spelled[spelled.index("(") + 1: -1].strip()
        return "c" if inside.isidentifier() and _given_as(F, inside, text, at) == "c" else "r"
    if re.match(r'(?:u8|[LuU])?"', spelled):
        return "l"
    if re.fullmatch(r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[[^\[\]]*\])*", spelled):
        if spelled in ("true", "false", "nullptr", "NULL", "this") or spelled in (F._ENUMERATORS or {}):
            return "r"
        fixed, _reached, _held = F._how_it_is_held(spelled, F._without_literals(text), at)
        return "c" if fixed else "l"
    if spelled.startswith("*"):
        return "l"
    if F._A_LITERAL_VALUE.match(spelled):
        return "r"
    made = re.match(r"([A-Za-z_][\w:]*)\s*(?:<[^;{}()]*>)?\s*[({]", spelled)
    if made is not None and any(
        head.group(2) == made.group(1).rpartition("::")[2] for head in F._CLASS_HEAD.finditer(text)
    ):
        return "r"
    held = F._deduced_type(spelled, text, at)
    if held is None:
        return "l"
    if getattr(held, "answers_a_reference", False) or held.rstrip().endswith("&"):
        return "c" if re.match(r"const\b", held) else "l"
    return "r"


#: What begins the name of a pack that is only ever forwarded. The C stage
#: hands each of these on as it was handed over - see `Lowerer.built_in_place`.
_ONLY_FORWARDED = "__forwarded_"


def _packs_named(text: str, F) -> str:
    """`A &&...a`, used in nothing but `forward<A>(a)...`, named as that."""

    bare = F._without_literals(text)
    edits: "list[tuple[int, int, str]]" = []
    for clause in _A_TEMPLATE.finditer(bare):
        begins = _angles_after(bare, clause.end() - 1)
        if begins < 0:
            continue
        head = re.compile(r"[^;{}()=]*?([A-Za-z_]\w*)\s*(\()").match(bare, begins)
        if head is None:
            continue
        shut = F._closing_paren(bare, head.start(2))
        pack = re.search(
            r"\b([A-Za-z_]\w*)\s*&&\s*\.\.\.\s*([A-Za-z_]\w*)\s*$", bare[head.end(): max(shut, 0)]
        )
        if pack is None or not re.search(
            rf"\b(?:typename|class)\s*\.\.\.\s*{pack.group(1)}\b", bare[clause.end(): begins]
        ):
            continue
        name = pack.group(2)
        opens = re.compile(r"[^;{}]*(\{)").match(bare, shut + 1)
        if opens is None or name.startswith("__"):
            continue
        try:
            end = F._matching(bare, opens.start(1))
        except ValueError:
            continue
        body = bare[shut: end]
        uses = [
            one.start() for one in re.finditer(
                # Not `: a(forward<A>(a)...)`, whose first is a member.
                rf"(?<![\w.]){re.escape(name)}\b(?!\s*[({{])", body
            )
        ]
        handed = list(_handed_on(name).finditer(body))
        if not handed or len(uses) != len(handed):
            continue
        for at in [head.end() + pack.start(2), *(shut + one for one in uses)]:
            edits.append((at, at + len(name), _ONLY_FORWARDED + name))
    for start, end, fresh in sorted(set(edits), reverse=True):
        text = text[:start] + fresh + text[end:]
    return text


def told_apart(text: str, F) -> str:
    """The text with a copy of each forwarding template for each way it is called."""

    if re.search(r"\bforward\s*<", text) is None:
        return text
    text = _packs_named(text, F)
    written: "set[str]" = set()
    at = 0
    while True:
        bare = F._without_literals(text)
        known: "dict[str, _Forwards | None]" = {}
        for one in _those_that_forward(F, text, bare):
            # Two of a name are told apart by what they take, which a third
            # and a fourth beside them would disturb.
            known[one.name] = None if one.name in known else one
        known = {name: one for name, one in known.items() if one is not None}
        if not known:
            return text
        calls = re.compile(
            r"(?<![\w~])(" + "|".join(re.escape(one) for one in sorted(known, key=len, reverse=True))
            + r")\s*(<[^<>;{}()]*>)?\s*(\()"
        )
        for found in calls.finditer(bare, at):
            one = known[found.group(1)]
            at = found.end(1)
            if found.start(1) == one.named:
                continue
            shut = F._closing_paren(bare, found.start(3))
            if shut < 0 or found.group(2) and "&" in found.group(2):
                continue
            handed = F._split_arguments(text[found.end(): shut])
            if len(handed) <= max(index for index, _type, _name in one.places):
                continue
            ways = "".join(
                _given_as(F, handed[index], text, found.start())
                for index, _type, _name in one.places
            )
            if set(ways) == {"l"}:
                continue
            fresh = f"{one.name}{_MARK}{ways}"
            text = text[: found.start(1)] + fresh + text[found.end(1):]
            at = found.start(1) + len(fresh)
            if fresh not in written:
                written.add(fresh)
                moved = len(fresh) - len(one.name)
                shift = moved if found.start(1) < one.end else 0
                if found.start(1) < one.start:
                    start, named, opened, shuts, end = (
                        place + moved for place in (one.start, one.named, one.opened, one.shut, one.end)
                    )
                else:
                    start, named, opened, shuts, end = (
                        one.start, one.named, one.opened, one.shut, one.end + shift
                    )
                copy = _written_for(F, text[start: end], one, ways, fresh, named - start, opened - start)
                text = f"{text[:end]} {copy}{text[end:]}"
                # What the copy hands on may be to another of these.
                at = 0
            break
        else:
            return text


def _written_for(F, copy: str, one: _Forwards, ways: str, fresh: str, named: int, opened: int) -> str:
    kind = dict(zip((index for index, _type, _name in one.places), ways))
    shut = F._closing_paren(F._without_literals(copy), opened)
    parameters = F._split_arguments(copy[opened + 1: shut])
    body = copy[shut:]
    for index, held, name in one.places:
        if kind[index] == "c":
            parameters[index] = f" const {held} &{name}" if index else f"const {held} &{name}"
        body = _handed_on(name).sub(
            f"std::move({name})" if kind[index] == "r" else name, body
        )
    return f"{copy[:named]}{fresh}{copy[named + len(one.name): opened + 1]}{','.join(parameters)}{body}"
