"""An owner of a derived object handed to a constructor taking one of its base.

`Bin(Op o, unique_ptr<Expr> l, unique_ptr<Expr> r)` given `make_unique<Num>(2)`:
the owner C++ converts is written here as the one that is taken, holding the
same object.
"""

from __future__ import annotations

from . import patterns as re

_OWNS = r"(unique_ptr|shared_ptr)\s*<\s*([A-Za-z_]\w*)\s*>"


def owners_of_bases(text: str, F) -> str:
    text = _enumerators_typed(text, F)
    takes = _constructors_taking_owners(text, F)
    if not takes:
        return text
    names = "|".join(map(re.escape, sorted(takes, key=len, reverse=True)))
    called = re.compile(
        rf"(?<![\w.>:~])(?:(?:make_unique|make_shared)\s*<\s*({names})\s*>|(?:new\s+)?({names}))"
        rf"(?:\s+[A-Za-z_]\w*)?\s*([({{])"
    )
    at = len(text) + 1
    # The last first: what is inside another call is written before it.
    while True:
        bare = F._without_literals(text)
        found = None
        for one in called.finditer(bare, 0, len(bare)):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        opening = found.start(3)
        shut = (
            F._closing_paren(bare, opening) if found.group(3) == "("
            else F._matching(bare, opening) - 1
        )
        if shut < 0 or re.compile(r"\s*(?::|\{|const\b)").match(bare, shut + 1):
            continue
        given = F._split_arguments(text[opening + 1: shut])
        wanted = takes[found.group(1) or found.group(2)].get(len(given))
        if not wanted:
            continue
        written = [
            _as_its_base(one, *wanted[index], text, found.start(), F) if index in wanted else one
            for index, one in enumerate(given)
        ]
        holds = ",".join(written)
        if found.group(1) and bare[found.start():].startswith("make_unique"):
            # What `make_unique` does, with the constructor it calls in sight.
            made = found.group(1)
            filled = re.compile(
                r"(?<![\w.>:])unique_ptr\s*<\s*([A-Za-z_]\w*)\s*>\s*[A-Za-z_]\w*\s*=\s*$"
            ).search(bare[: found.start()])
            holder = filled.group(1) if filled is not None else made
            text = (
                text[: found.start()] + f"unique_ptr<{holder}>(new {made}({holds}))"
                + text[shut + 1:]
            )
        elif written != given:
            text = text[: opening + 1] + holds + text[shut:]


def _constructors_taking_owners(
    text: str, F
) -> "dict[str, dict[int, dict[int, tuple[str, str]]]]":
    """Each class, by how many arguments, which of them are owners and of what."""

    bare = F._without_literals(text)
    out: "dict[str, dict[int, dict[int, tuple[str, str]]]]" = {}
    for head in F._CLASS_HEAD.finditer(bare):
        owner = head.group(2)
        if owner.startswith("__") or owner in ("unique_ptr", "shared_ptr"):
            continue
        inside = bare[head.end(): F._matching(bare, head.end() - 1) - 1]
        seen: "dict[int, dict[int, tuple[str, str]] | None]" = {}
        for one in re.finditer(rf"(?<![\w~.>:]){re.escape(owner)}\s*\(", inside):
            shut = F._closing_paren(inside, one.end() - 1)
            if shut < 0 or re.compile(r"\s*(?:noexcept\s*)?[:{;=]").match(inside, shut + 1) is None:
                continue
            parts = [part for part in F._split_arguments(inside[one.end(): shut]) if part.strip()]
            held = {
                index: match.groups()
                for index, part in enumerate(parts)
                for match in [re.match(rf"\s*(?:const\s+)?{_OWNS}\s*(?:&&|&)?\s*\w*\s*$", part)]
                if match is not None
            }
            seen[len(parts)] = None if len(parts) in seen else held
        kept = {many: held for many, held in seen.items() if held}
        if kept:
            out[owner] = kept
    return out


def _as_its_base(given: str, kind: str, base: str, text: str, at: int, F) -> str:
    spelled = given.strip()
    made = re.match(r"make_(unique|shared)\s*<\s*([A-Za-z_]\w*)\s*>\s*\(", spelled)
    if made is not None:
        if made.group(2) == base or F._closing_paren(spelled, made.end() - 1) != len(spelled) - 1:
            return given
        if kind == "unique_ptr" and made.group(1) == "unique":
            return f"unique_ptr<{base}>(new {made.group(2)}({spelled[made.end(): -1]}))"
        return f"{kind}<{base}>({spelled})"
    built = re.match(r"unique_ptr\s*<\s*([A-Za-z_]\w*)\s*>\s*(?=\(\s*new\s+\1\s*[({])", spelled)
    if built is not None and F._closing_paren(spelled, built.end()) == len(spelled) - 1:
        return given if built.group(1) == base else f"{kind}<{base}>{spelled[built.end():]}"
    moved = re.fullmatch(rf"(?:move|{F._TAKEN})\s*\(\s*([A-Za-z_]\w*)\s*\)", spelled)
    if moved is None or kind != "unique_ptr":
        return given
    declared = None
    for declared in re.finditer(
        rf"(?<![\w.>:])(?:auto\s+{moved.group(1)}\s*=\s*make_unique\s*<\s*([A-Za-z_]\w*)\s*>"
        rf"|unique_ptr\s*<\s*([A-Za-z_]\w*)\s*>\s*{moved.group(1)}\s*[;=({{,)])", text[:at],
    ):
        pass
    if declared is None or (declared.group(1) or declared.group(2)) == base:
        return given
    return f"unique_ptr<{base}>({moved.group(1)}.release())"


def _enumerators_typed(text: str, F) -> str:
    """`make_unique<Bin>(Op::Add, ...)` with the enumeration said of `Op::Add`."""

    bare = F._without_literals(text)
    of: "dict[str, str]" = {}
    for found in re.finditer(
        r"(?<![\w.>])enum\s+(class\s+|struct\s+)?([A-Za-z_]\w*)\s*(?::[^{};]*)?\{([^{}]*)\}", bare
    ):
        for part in found.group(3).split(","):
            name = part.split("=")[0].strip()
            if name:
                of[f"{found.group(2)}::{name}"] = found.group(2)
                if not found.group(1):
                    of[name] = found.group(2)
    if not of:
        return text
    calls = re.compile(r"(?<![\w.>])(?:make_unique|make_shared)\s*<[^<>;{}()]*>\s*\(")
    for found in reversed(list(calls.finditer(bare))):
        now = F._without_literals(text)
        shut = F._closing_paren(now, found.end() - 1)
        if shut < 0:
            continue
        given = F._split_arguments(text[found.end(): shut])
        written = [
            f"static_cast<{of[key]}>({one.strip()})"
            if (key := re.sub(r"\s+", "", one)) in of else one
            for one in given
        ]
        if written != given:
            text = text[: found.end()] + ",".join(written) + text[shut:]
    return text
