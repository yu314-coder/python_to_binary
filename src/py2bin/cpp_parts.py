"""What is taken apart when building an object from a list is cut short.

`Two t{T(1), T(-2)}` builds a `T` in each member, one after the other. If the
second throws there never was a `Two`: C++ destroys the first member and
nothing else. Whatever writes such a list out says so with two marks,

    __py2bin_part(t.x, T);      this much of it stands
    __py2bin_finished(t);       and now all of it does

and once the exception pass has put its tests in, they become what the pass
that places destructors reads: the part is an object of its own from where it
was built until the whole is there, and the whole is one only from then on.
Where nothing between the marks can throw they are only taken out.
"""

from __future__ import annotations

import re

PART = "__py2bin_part"
FINISHED = "__py2bin_finished"
#: The block an object is built in, which goes back if it never is one.
BLOCK = "__py2bin_block_of"

#: An object whose bytes have gone on to be the object somewhere else.
GONE = "__py2bin_gone"

_MARKED = re.compile(rf"\s*\b({PART}|{FINISHED}|{BLOCK}|{GONE})\s*\(([^;]*)\)\s*;")


def part(place: str, kind: str) -> str:
    return f"{PART}({place}, {kind});"


def finished(name: str) -> str:
    return f"{FINISHED}({name});"


def block_of(name: str, back: int) -> str:
    return f"{BLOCK}({name}, {back});"


def gone(name: str) -> str:
    return f"{GONE}({name});"


def given_away(name: str, body: str) -> bool:
    return GONE in body and re.search(
        rf"\b{GONE}\s*\(\s*{re.escape(name)}\s*\)", body
    ) is not None


def moved_whole(to: str, of: str, kind: str) -> str:
    """The bytes at one address put at another, as a statement."""

    return (
        f"for (unsigned long __at_0 = 0; __at_0 < sizeof({kind}); ++__at_0) "
        f"{{ ((unsigned char *)({to}))[__at_0] = ((unsigned char *)({of}))[__at_0]; }}"
    )


#: `T a[2] = { T *call = fill(here, 2); if (thrown) { leave } call};`
_FILLED_THEN_TESTED = re.compile(
    r"(?<![.\w>])(\w+\s+(\w+)\s*\[[^\[\];]*\]\s*=\s*)\{([^{}]*(?:\{[^{}]*\}[^{}]*)*?)"
    r"\b\w+\s*\*\s*(__py2bin_call_\d+)\s*=\s*(__py2bin_filled_\d+\s*\([^;]*\))\s*;"
    r"\s*(if \(__py2bin_thrown\) \{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})\s*\4\s*\}\s*;"
)

#: The same with the call ahead of the array: `T *call = fill(here, 2);
#: if (thrown) { leave } T a[2] = {call};`
_FILLED_AND_TESTED_AHEAD = re.compile(
    r"(?<![.\w>])\w+\s*\*\s*(__py2bin_call_\d+)\s*=\s*(__py2bin_filled_\d+\s*\([^;]*\))\s*;"
    r"\s*(if \(__py2bin_thrown\) \{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})"
    r"\s*(\w+\s+(\w+)\s*\[[^\[\];]*\]\s*=\s*)\{\s*\1\s*\}\s*;"
)


def without_marks(text: str) -> str:
    return _MARKED.sub("", text) if "__py2bin_" in text else text


def settle(text: str, frontend, filename: str) -> str:
    """The marks as what the destructor pass reads, or gone."""

    if "__py2bin_filled_" in text and frontend._THROWN in text:
        # The test goes after the array and not inside it, and the array is
        # one only from there on.
        text = _FILLED_THEN_TESTED.sub(
            lambda one: (
                f"{one.group(3)}{one.group(1)}{{{one.group(5)}}}; {one.group(6)} "
                f"{frontend._BUILT_MARK}({one.group(2)});"
            ),
            text,
        )
        text = _FILLED_AND_TESTED_AHEAD.sub(
            lambda one: (
                f"{one.group(4)}{{{one.group(2)}}}; {one.group(3)} "
                f"{frontend._BUILT_MARK}({one.group(5)});"
            ),
            text,
        )

    if FINISHED not in text:
        return text
    code = frontend._without_literals(text)
    edits: "list[tuple[int, int, str]]" = []
    waiting: "list[tuple[int, int, str, str]]" = []
    for found in _MARKED.finditer(code):
        said = found.group(1)
        inside = found.group(2)
        if said == GONE:
            continue
        if said != FINISHED:
            place, _comma, kind = inside.rpartition(",")
            waiting.append((found.start(), found.end(), place.strip(), f"{said} {kind.strip()}"))
            continue
        name = inside.strip()
        own = [one for one in waiting if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", one[2])]
        waiting = [one for one in waiting if one not in own]
        opened = frontend._enclosing_brace(code, found.start())
        starts = [
            one.end() for one in re.finditer(
                rf"\b{frontend._FILLED_MARK}\s*\(\s*{re.escape(name)}\s*\)\s*;",
                code[max(opened, 0): found.start()],
            )
        ]
        first = max(opened, 0) + starts[-1] if starts else (
            own[0][0] if own else found.start()
        )
        tested = frontend._THROWN in code[first: found.start()]
        if not tested:
            for start, end, _place, _kind in own:
                edits.append((start, end, ""))
            edits.append((found.start(), found.end(), ""))
            continue
        between = code[first: found.start()]
        for loop in re.finditer(r"\bfor\s*\(", between):
            ends = between.find("{", loop.end())
            if ends >= 0 and frontend._THROWN in between[
                ends: frontend._matching(between, ends)
            ]:
                raise frontend.CppTranslationError(
                    filename, 0,
                    f"an array in `{name}` whose list leaves elements to a default "
                    f"constructor that can throw; write a value for each element",
                )
        for start, end, place, kind in own:
            edits.append((
                start, end,
                f" {PART}({place}, {kind.split(' ', 1)[1]});"
                if kind.startswith(PART + " ")
                else f" {PART}({place}, {BLOCK} {kind.split(' ', 1)[1]});",
            ))
        ended = " ".join(
            f"{frontend._EXPIRED_MARK}({place});" for _s, _e, place, _k in own
        )
        whole = f" {frontend._BUILT_MARK}({name});" if name.isidentifier() else ""
        edits.append((found.start(), found.end(), f" {ended}{whole}"))
    for start, end, _place, _kind in waiting:
        edits.append((start, end, ""))
    for start, end, written in sorted(edits, reverse=True):
        text = text[:start] + written + text[end:]
    return text


def standing(body: str) -> "dict[str, str]":
    """Each part this scope builds, and the class it is of."""

    if PART not in body:
        return {}
    return {
        found.group(1).strip(): found.group(2).strip()
        for found in re.finditer(rf"\b{PART}\s*\(([^;]*),([^;,]*)\)\s*;", body)
    }


def built_at(name: str, body: str) -> "int | None":
    if PART not in body:
        return None
    found = re.search(rf"\b{PART}\s*\(\s*{re.escape(name)}\s*,[^;,]*\)\s*;", body)
    return found.end() if found is not None else None


#: `struct T made; f(&made, ...); [test] __py2bin_copy_into(&place, &made);
#: [test] T__dtor(&made);` - an answer that has one use, and is copied to it.
_LEFT = r"\s*if \(__py2bin_thrown\) \{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}"
_ANSWERED_THEN_PLACED = re.compile(
    r"struct (\w+) (__py2bin_(?:value|call|temp|made)_\d+);\s*(\w+)\(([^;{}]*)\);"
    rf"((?:{_LEFT})?)(\s*)"
    r"__py2bin_copy_(?:into|or_throw)\(&([\w.\[\]]+(?:->[\w.\[\]]+)*), &\(?\2\)?\);"
    rf"(?:{_LEFT})?\s*"
    r"\1__dtor\(&\2\);"
)


def built_there(text: str, frontend) -> str:
    """An answer built in the member it is for, as C++ builds it.

    The C has it in an object of its own first, which is copied to the member
    and taken apart: one more object than there is.
    """

    if "__py2bin_copy_" not in text:
        return text
    code = frontend._without_literals(text)
    edits = []
    for found in _ANSWERED_THEN_PLACED.finditer(code):
        name, place = found.group(2), found.group(7)
        handed = re.findall(rf"(?<!\w){name}(?!\w)", found.group(4))
        if (
            len(handed) != 1 or name in found.group(5)
            or not re.search(rf"(?:^|, ?)&{name}(?=\s*(?:,|$))", found.group(4))
        ):
            continue
        # The place is no part of what the call is handed.
        root = re.match(r"\w+", place).group()
        if re.search(rf"(?<!\w){root}(?!\w)", found.group(4)):
            continue
        edits.append((
            found.start(), found.end(),
            f"{found.group(3)}("
            + re.sub(
                rf"&{name}(?!\w)", lambda _one: f"&{place}", text[found.start(4): found.end(4)]
            )
            + ");"
            + f"{text[found.start(5): found.end(5)]}{found.group(6)}",
        ))
    for start, end, written in reversed(edits):
        text = text[:start] + written + text[end:]
    return text


#: `struct T made; f(&made, ...);`, an object a call or a constructor builds.
_ANSWERED = re.compile(
    r"struct (\w+) (__py2bin_(?:value|temp|brace|made)_\d+);\s*(\w+)\(([^;{}]*)\);"
)


def _end_of_the_block(code: str, at: int) -> int:
    """Where the block `at` stands in is closed."""

    depth = 0
    for one in re.compile(r"[{}]").finditer(code, at):
        depth += 1 if one.group() == "{" else -1
        if depth < 0:
            return one.start()
    return len(code)


def made_there(text: str, frontend) -> str:
    """`new T(give())`: what the call answers built in the storage `new` gets.

    The C builds it in an object of its own and makes the new one from that.
    Where that is the only use there is of it, it is the new one.
    """

    if "__new" not in text:
        return text
    code = frontend._without_literals(text)
    done = 0
    while True:
        found = _ANSWERED.search(code, done)
        if found is None:
            return text
        done = found.start() + 1
        kind, name = found.group(1), found.group(2)
        if len(re.findall(rf"&{name}(?!\w)", found.group(4))) != 1:
            continue
        ends = _end_of_the_block(code, found.end())
        after = code[found.end(): ends]
        copied = list(re.finditer(
            rf"(?<!\w){kind}__(?:new_copy|new__1__{kind}|new)\(\(?&\(?{name}\)*", after
        ))
        gone = list(re.finditer(rf"{kind}__dtor\(&{name}\);", after))
        if len(copied) != 1 or len(re.findall(rf"(?<!\w){name}(?!\w)", after)) != 1 + len(gone):
            continue
        shut = frontend._closing_paren(
            code, code.index("(", found.end() + copied[0].start())
        )
        if code[found.end() + copied[0].end(): shut + 1].strip(") "):
            continue
        edits = [(found.end() + copied[0].start(), shut + 1, name)] + [
            (found.end() + one.start(), found.end() + one.end(), "") for one in gone
        ]
        given = re.sub(
            rf"&{name}(?!\w)", name, text[found.start(4): found.end(4)]
        )
        edits.append((
            found.start(), found.end(),
            f"struct {kind} *{name} = (struct {kind} *)malloc(sizeof(struct {kind})); "
            f"{found.group(3)}({given});",
        ))
        for start, end, written in sorted(edits, reverse=True):
            text = text[:start] + written + text[end:]
        code = frontend._without_literals(text)
