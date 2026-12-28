"""A class anything is written to: `log << "n=" << n;`.

    template<class T> Log &operator<<(const T &t)      a member
    template<class T> Log &operator<<(Log &l, const T &t)

Used only for a program that was refused as it was written; see
`cpp_second_reading`. A template's copies are made for the calls there are of
it by name, and an operator is not called by one. So each such template gets
a name, and each chain that begins with one of its class is written as the
calls it is.
"""

from __future__ import annotations

from . import patterns as re

_NAMES = {"<<": "__py2bin_written", ">>": "__py2bin_taken"}
_HEAD = re.compile(
    r"\btemplate\s*<([^<>]*)>\s*(?:(?:inline|friend)\s+)*([A-Za-z_]\w*)\s*&\s*operator\s*(<<|>>)\s*(\()"
)


#: A call's parentheses and what is in them, three deep.
_BALANCED = r"\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"


def written_to_by_name(text: str, F) -> str:
    owners: "dict[tuple[str, str], bool]" = {}
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _HEAD.search(bare, at)
        if found is None:
            break
        at = found.end()
        shut = F._closing_paren(bare, found.start(4))
        if shut < 0 or re.compile(r"\s*\{").match(bare, shut + 1) is None:
            continue
        owner, sign = found.group(2), found.group(3)
        given = [one.strip() for one in F._split_arguments(text[found.end(): shut])]
        named = {one for one, _type, _pack in F._template_parameters(found.group(1))}
        taken = re.sub(r"\bconst\b|&", " ", given[-1] if given else "").split()
        if owner in ("ostream", "istream") or not taken or taken[0] not in named or len(taken) > 2:
            continue  # over a class template's copies, which are written out
        around = F._class_around(bare, found.start())
        if around is not None and around[1] == owner and len(given) == 1:
            member = True
        elif len(given) == 2 and re.match(rf"{owner}\s*&\s*\w+$", given[0]):
            member = False
        else:
            continue
        if owners.setdefault((owner, sign), member) != member:
            return text  # both ways at once
        # The word alone: the rest of the head stands as it is.
        begins = bare.index("operator", found.start(2))
        text = f"{text[:begins]}{_NAMES[sign]}{text[found.start(4):]}"
        at = begins
    if not owners:
        return text
    return _chains(text, owners, F)


def _others(text: str, owner: str, sign: str, F) -> "list[str]":
    """What the class's own `operator<<` that are no templates take."""

    bare = F._without_literals(text)
    return [
        _plain(re.sub(r"(?<=[\w*&>\s])(?<!\w)[A-Za-z_]\w*\s*(\[\s*\])?\s*$", r"\1", one.group(1))
               if re.search(r"[\w>]\s*[*&\s]\s*[A-Za-z_]\w*\s*(?:\[\s*\])?\s*$", one.group(1))
               and not re.fullmatch(r"\s*(?:(?:const|unsigned|signed|long|short|int|char)\s*)+[*&\s]*", one.group(1))
               else one.group(1))
        for one in re.finditer(
            rf"\b{owner}\s*&\s*operator\s*{re.escape(sign)}\s*\(\s*([^;{{}}(),]*)\)", bare
        )
    ]


def _plain(kind: str) -> str:
    """A type as one spelling: no `const`, no `&`, an array as a pointer."""

    kind = re.sub(r"\b(?:const|volatile|struct|class)\b|&", " ", kind)
    kind = re.sub(r"\[[^\]]*\]", "*", kind).replace("*", " * ")
    words = kind.split()
    from .cpp_constant_values import type_named

    if "*" not in words:
        return type_named(" ".join(words), False) or " ".join(words)
    return " ".join(words)


def _answers_itself(text: str, owner: str, sign: str, F) -> bool:
    """Whether each of the class's writes ends in `return *this;`, and only so."""

    bare = F._without_literals(text)
    for one in re.finditer(
        rf"\b{owner}\s*&\s*(?:operator\s*{re.escape(sign)}|{_NAMES[sign]})\s*(\()", bare
    ):
        opens = re.compile(r"\s*\{").match(bare, F._closing_paren(bare, one.start(1)) + 1)
        if opens is None:
            return False
        inside = bare[opens.end(): F._matching(bare, opens.end() - 1)]
        if re.findall(r"\breturn\b\s*([^;]*?)\s*;", inside) != ["*this"]:
            return False
    return True


def _what_is_written(operand: str, text: str, at: int, F) -> "str | None":
    """The type of what one `<<` is handed, or None where it is not known."""

    if re.fullmatch(r"(?:\"(?:[^\"\\]|\\.)*\"\s*)+", operand):
        return "char *"
    if re.fullmatch(r"'(?:[^'\\]|\\.)+'", operand):
        return "char"
    if operand in ("true", "false") or operand.startswith("!") or re.search(
        r"[<>=!]=|&&|\|\||(?<![<>-])[<>](?![<>=])", re.sub(r"\w\s*<[\w\s:,*&]*>\s*[({]", "", F._without_literals(operand))
    ) and "?" not in operand:
        return "bool"
    kind = F._deduced_type(operand, text, at)
    return _plain(kind) if kind else None


def _chains(text: str, owners, F) -> str:
    signs = "|".join(sorted({re.escape(sign) for _owner, sign in owners}))
    begins = re.compile(
        rf"(?<![\w.>)\]])(\*?)([A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*"
        rf"(?:\s*{_BALANCED})?)\s*({signs})(?!=)"
    )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = begins.search(bare, at)
        if found is None:
            return text
        at = found.end()
        star, first, sign = found.groups()
        kind = F._deduced_type(first, text, found.start()) if not first.endswith(")") else None
        if first.endswith(")"):
            made = re.fullmatch(r"([A-Za-z_]\w*)\s*\(.*\)", first, re.S)
            kind = made.group(1) if made else None
            if (kind, sign) not in owners:
                kind = F._deduced_type(first, text, found.start())
        held = re.sub(r"\b(?:const|struct|class)\b|&", " ", kind or "").strip()
        if star:
            if not held.endswith("*"):
                continue
            held = held[:-1].strip()
        if (held, sign) not in owners:
            continue
        member = owners[(held, sign)]
        ends = F._statement_end(text, found.end())
        if ends < 0:
            continue
        for limit in (
            F._top_level_comma(text, found.end(), ends),
            F._binds_less_than_a_shift(text, found.end(), ends),
        ):
            if limit >= 0:
                ends = min(ends, limit)
        own = _others(text, held, sign, F)
        reached = f"(*{first})" if star else first
        # One call each where the whole statement is this, and each of them
        # answers what it was asked of: a template is found by what it is
        # called on, and that is a name then.
        apart = own and member and not first.endswith(")") and (
            re.search(r"[;{})]\s*$", bare[: found.start()]) and bare[ends: ends + 1] == ";"
        ) and _answers_itself(text, held, sign, F)
        steps: "list[str]" = []
        for piece in F._split_on_operator(text[found.end(): ends], sign):
            operand = piece.strip()
            taken = _what_is_written(operand, text, found.start(), F) if own else None
            if own and taken is None:
                return text  # which of them it is cannot be said
            if own and taken in own:
                reached = f"{reached}.operator{sign}({operand})"
            elif member:
                reached = f"{reached}.{_NAMES[sign]}({operand})"
            else:
                reached = f"{_NAMES[sign]}({reached}, {operand})"
            if apart:
                steps.append(reached)
                reached = f"(*{first})" if star else first
        if apart:
            reached = f"{{ {'; '.join(steps)}; }}"
            ends += 1
        text = f"{text[:found.start()]}{reached}{text[ends:]}"
        at = found.start() + 1
