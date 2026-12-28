"""Operators that answer what they reach, called by a name.

    (*holder).run();     holder.__py2bin_reached().run();
    take(wrapper);       take(wrapper.__py2bin_as_Part());

Used only for a program that was refused as it was written; see
`cpp_second_reading`. A method answering a reference can stand anywhere in an
expression; its operator could not be followed everywhere. So each such
operator is written a second time as a method, and each use of it becomes a
call of that.
"""

from __future__ import annotations

from . import patterns as re

_REACHED = "__py2bin_reached"
_ARROW = "__py2bin_through"
_TYPE = r"(?:const\s+)?[A-Za-z_]\w*(?:\s*<[^;{}()]*>)?(?:\s+const)?"


def reached_by_name(text: str, F, reader) -> str:
    text, stars, arrows, turns = _written_twice(text, F)
    if arrows:
        text = _arrows(text, F, arrows, reader)
    if stars:
        text = _stars(text, F, stars, reader)
    if any(not kind.startswith("=") for each in turns.values() for kind in each):
        text = _turned(text, F, turns, reader)
    if any(kind.startswith("=") for each in turns.values() for kind in each):
        text = _made_by_a_cast(text, F, turns, reader)
    return text


def _written_twice(text: str, F):
    """The text with the methods in it, and the classes that have each."""

    shipped = F._classes_shipped()
    stars, arrows, turns, edits = set(), set(), {}, []
    bare = F._without_literals(text)
    names = {
        head.group(2) for head in F._CLASS_HEAD.finditer(bare)
        if head.group(2) not in shipped and not head.group(2).startswith("__")
    }
    for head in F._CLASS_HEAD.finditer(bare):
        owner = head.group(2)
        if owner not in names:
            continue
        ends = F._matching(bare, head.end() - 1) - 1
        level = F._at_its_own_level(bare[head.end(): ends])
        for one in re.finditer(
            rf"(?<=[;{{}}:])\s*((?:virtual\s+|inline\s+|constexpr\s+)*)(?:({_TYPE})\s*(&?)\s*operator\s*(\*|->)"
            rf"|operator\s+({_TYPE})\s*(&?))\s*\(\s*\)\s*(const\b)?[^;{{}}]*(\{{)",
            ";" + level,
        ):
            opened = head.end() + one.start(8) - 1
            body = text[opened: F._matching(bare, opened)]
            held = f" {one.group(7)}" if one.group(7) else ""
            if one.group(4) == "*" and one.group(3):
                stars.add(owner)
                made = f" {one.group(2)} &{_REACHED}(){held} {body}"
            elif one.group(4) == "->" and not one.group(3) and (
                re.sub(r"\bconst\b", "", one.group(2)).split("<")[0].strip() in names
            ):
                arrows.add(owner)
                made = f" {one.group(2)} {_ARROW}(){held} {body}"
            elif one.group(5):
                kind = re.sub(r"\bconst\b", "", one.group(5)).strip()
                if not one.group(6):
                    if kind.split("<")[0] not in names:
                        continue
                    kind = f"={kind}"
                called = f"__py2bin_as_{re.sub(r'[^A-Za-z0-9]+', '_', kind).strip('_')}"
                turns.setdefault(owner, {})[kind] = called
                made = f" {one.group(5)} {one.group(6)}{called}(){held} {body}"
            else:
                continue
            edits.append((head.end() + len(level), made))
    for where, made in sorted(edits, reverse=True):
        # In the open part, whatever the part before it was.
        text = f"{text[:where]} public:{made} {text[where:]}"
    return text, stars, arrows, turns


_NAMED = (
    r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*(?:\(\s*\))?|\s*\[[^\[\]();{}]*\])*"
)


def _what_it_holds(kind: "str | None", F, reader) -> "tuple[str, list[str]]":
    from .cpp_spelled_out import _type_parts

    if kind is None or kind.rstrip().endswith("*"):
        return "", []
    return _type_parts(reader.known(kind))


def _stars(text: str, F, stars: "set[str]", reader) -> str:
    """`*x`, `(*x)` and `**x`, where `x` is an object of one of them."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.compile(rf"(\*)\s*({_NAMED})(?!\s*\()").finditer(bare, at):
            ahead = bare[: one.start()].rstrip()
            if re.search(r"[\w)\]>]$", ahead) and not re.search(
                r"(?<!\w)(?:return|else|case|throw)$", ahead
            ):
                continue  # a product, or a declaration
            if one.group(2) == "this":
                continue  # a pointer, so the object itself
            found = one
            break
        if found is None:
            return text
        at = found.end(1)
        named = found.group(2)
        reading = reader(text, F)
        kind = _kind_through(reading, named, found.start(), stars, F)
        name, _given = _what_it_holds(kind, F, reading)
        if name not in stars:
            continue
        begins, ends = found.start(), found.end()
        made = f"{named}.{_REACHED}()"
        around = re.search(r"\(\s*$", bare[:begins])
        shut = re.compile(r"\s*\)").match(bare, ends)
        if around is not None and shut is not None and not re.search(
            r"(?:[\w>\])]|\b(?:if|while|for|switch))\s*$", bare[: around.start()]
        ):
            begins, ends = around.start(), shut.end()
        text = f"{text[:begins]}{made}{text[ends:]}"
        # Again from the star before it, if there is one: `**x`.
        at = max(0, begins - 2)


def _kind_through(reading, named: str, at: int, stars, F) -> "str | None":
    """The type of `x.__py2bin_reached()`: what `x` holds."""

    if not named.endswith("()"):
        return reading.kind_of(named, at)
    inner, _, called = named.rpartition(".")
    held = _kind_through(reading, inner, at, stars, F)
    if held is None or called != f"{_REACHED}()":
        return None
    return _answered_by(reading, held, _REACHED, F)


def _answered_by(reading, held: str, method: str, F) -> "str | None":
    name, given = _what_it_holds(held, F, reading)
    head = F._class_body_of(reading.text, name)
    if head is None:
        return None
    read = re.compile(rf"({_TYPE})\s*&?\s*{method}\s*\(").search(reading.text, head.end())
    user = reading.classes.get(name)
    if read is None or user is None:
        return None
    means = dict(zip(user.given, given))
    return re.sub(
        r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()),
        re.sub(r"\bconst\b", "", read.group(1)),
    ).strip()


def _arrows(text: str, F, arrows: "set[str]", reader) -> str:
    """`d->run()` where `operator->` answers an object with one of its own."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"(?<![\w.>])([A-Za-z_]\w*)\s*->").search(bare, at)
        if found is None:
            return text
        at = found.end()
        reading = reader(text, F)
        name, _given = _what_it_holds(reading.kind_of(found.group(1), found.start()), F, reading)
        if name not in arrows:
            continue
        text = f"{text[:found.end(1)]}.{_ARROW}()->{text[found.end():]}"
        at = found.end(1) + len(_ARROW)


def _turned(text: str, F, turns: "dict[str, dict[str, str]]", reader) -> str:
    """An object given where a reference to what it turns into is wanted."""

    at = 0
    kinds = "|".join(sorted({
        re.escape(kind) for each in turns.values() for kind in each if not kind.startswith("=")
    }, key=len, reverse=True))
    while True:
        bare = F._without_literals(text)
        found = re.compile(
            rf"\bstatic_cast\s*<\s*(?:const\s+)?({kinds})\s*&\s*>\s*\(\s*([A-Za-z_]\w*)\s*\)"
            rf"|(?<![\w<])({kinds})\s*&\s*[A-Za-z_]\w*\s*=\s*([A-Za-z_]\w*)\s*(?=;)"
            r"|(?<![\w.>])([A-Za-z_]\w*)\s*\(([^;{}]*)\)"
        ).search(bare, at)
        if found is None:
            return text
        at = found.start() + 1
        reading = reader(text, F)
        if found.group(5) is None:
            wanted, given = (
                (found.group(1), 2) if found.group(1) else (found.group(3), 4)
            )
            name, _held = _what_it_holds(
                reading.kind_of(found.group(given), found.start()), F, reading
            )
            called = turns.get(name, {}).get(wanted)
            if called is None:
                continue
            made = f"{found.group(given)}.{called}()"
            begins = found.start() if given == 2 else found.start(4)
            text = f"{text[:begins]}{made}{text[found.end():]}"
            at = begins + len(made)
            continue
        opened = bare.index("(", found.end(5))
        shut = F._closing_paren(bare, opened)
        if shut < 0:
            continue
        parts = F._split_arguments(text[opened + 1: shut])
        changed = False
        for index, part in enumerate(parts):
            if not part.strip().isidentifier():
                continue
            name, _held = _what_it_holds(
                reading.kind_of(part.strip(), found.start()), F, reading
            )
            if name not in turns:
                continue
            wanted = reading.of_a_call(found.group(5), index, len(parts), found.start())
            called = turns[name].get(reading.known(wanted or "")) if "&" in (wanted or "") else None
            if called is not None:
                parts[index] = f"{part.strip()}.{called}()"
                changed = True
        if changed:
            text = f"{text[:opened + 1]}{', '.join(parts)}{text[shut:]}"


def _made_by_a_cast(text: str, F, turns: "dict[str, dict[str, str]]", reader) -> str:
    """`static_cast<R>(m)` and `(R)m`, where `m` says what `R` it is."""

    at = 0
    kinds = "|".join(sorted(
        {re.escape(kind[1:]) for each in turns.values() for kind in each if kind.startswith("=")},
        key=len, reverse=True,
    ))
    while True:
        bare = F._without_literals(text)
        found = re.compile(
            rf"\bstatic_cast\s*<\s*({kinds})\s*>\s*\(\s*([A-Za-z_]\w*)\s*\)"
            rf"|(?<![\w)\]>])\(\s*({kinds})\s*\)\s*([A-Za-z_]\w*)(?!\s*[\w(\[.]|->)"
        ).search(bare, at)
        if found is None:
            return text
        at = found.start() + 1
        wanted, given = found.group(1) or found.group(3), found.group(2) or found.group(4)
        reading = reader(text, F)
        name, _held = _what_it_holds(reading.kind_of(given, found.start()), F, reading)
        called = turns.get(name, {}).get(f"={wanted}")
        if called is not None:
            text = f"{text[:found.start()]}{given}.{called}(){text[found.end():]}"
