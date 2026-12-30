"""A conversion that is a template: `template <class T> operator T() const`.

It is written as a member template with a name, and what asks for it as a call
that says which it wants:

    (int)cell; static_cast<int>(cell); int n = cell;    cell.__py2bin_given_as<int>()

Where one is wanted without a type written there, nothing is changed, and the
compiler turns the program away: a class is no number to C.
"""

from . import patterns as re

INTO = "__py2bin_given_as"

_WRITTEN = re.compile(
    r"\btemplate\s*<\s*(?:class|typename)\s+([A-Za-z_]\w*)\s*>\s*((?:(?:inline|constexpr|explicit)\s+)*)"
    r"operator\s+\1\s*\(\s*\)"
)
_KIND = (
    r"(?:const\s+)?(?:(?:unsigned|signed|long|short|int|char|double|float|bool|size_t|wchar_t)"
    r"(?:\s+(?:unsigned|signed|long|short|int|char|double))*|[A-Za-z_]\w*(?:\s*<[^;{}()]*>)?)"
)
_CAST = re.compile(rf"\bstatic_cast\s*<\s*({_KIND})\s*>\s*(\()")
_PLAIN_CAST = re.compile(rf"(?<![\w\])>])\(\s*({_KIND})\s*\)\s*(?=[A-Za-z_(])")
#: `(long)*p`, which with any other word there multiplies.
_CAST_OF_REACHED = re.compile(
    r"(?<![\w\])>])\(\s*((?:(?:unsigned|signed|long|short|int|char|double|float|bool|size_t)\s*)+)\)\s*\*(?=[A-Za-z_(])"
)
_AS_A_CALL = re.compile(r"(?<![\w.>:])(int|char|double|float|bool|long|short|unsigned|size_t)\s*(\()")
_GIVEN = re.compile(rf"(?<=[;{{}}(])(\s*)({_KIND})(\s+[A-Za-z_]\w*\s*=\s*)([^;{{}}]+)(?=;)")
_A_VALUE = re.compile(r"[A-Za-z_]\w*(?:\s*(?:\.|->|::)\s*[A-Za-z_]\w*)*")


def said_as_calls(text: str, F) -> str:
    if "operator" not in text or _WRITTEN.search(text) is None:
        return text
    holders: "dict[str, bool]" = {}
    while (one := _WRITTEN.search(text)) is not None:
        around = F._class_around(text, one.start())
        if around is None:
            return text
        if around[1] in holders:
            return text
        holders[around[1]] = "explicit" in one.group(2)
        text = f"{text[:one.start()]}template <class {one.group(1)}> {one.group(1)} {INTO}(){text[one.end():]}"

    def holder(value: str, at: int) -> str:
        kind = F._deduced_type(value, text, at) or ""
        kind = re.sub(r"\b(?:const|volatile|struct)\b|&", " ", kind).strip()
        return kind if kind in holders else ""

    def ends_at(bare: str, at: int) -> int:
        """Where the value a cast in front of `at` is of ends."""

        if bare[at] == "(":
            at = F._closing_paren(bare, at) + 1
        else:
            at = _A_VALUE.match(bare, at).end()
        while True:
            further = re.compile(r"\s*(?:(?:\.|->)\s*[A-Za-z_]\w*|([(\[]))").match(bare, at)
            if further is None:
                return at
            if further.group(1) == "(":
                at = F._closing_paren(bare, further.end() - 1) + 1
            elif further.group(1) == "[":
                at = bare.index("]", further.end()) + 1
            else:
                at = further.end()

    at = 0
    while True:
        bare = F._without_literals(text)
        found = []
        for pattern in (_CAST, _AS_A_CALL):
            if (one := pattern.search(bare, at)) is not None:
                shut = F._closing_paren(bare, one.start(2))
                found.append((one.start(), one.end(), shut, shut + 1, one.group(1)))
        if (one := _PLAIN_CAST.search(bare, at)) is not None:
            stop = ends_at(bare, one.end())
            found.append((one.start(), one.end(), stop, stop, one.group(1)))
        if (one := _CAST_OF_REACHED.search(bare, at)) is not None:
            stop = ends_at(bare, one.end())
            found.append((one.start(), one.end() - 1, stop, stop, one.group(1)))
        if (one := _GIVEN.search(bare, at)) is not None:
            found.append((one.start(4), one.start(4), one.end(4), one.end(4), one.group(2)))
        if not found:
            return text
        begin, start, stop, end, kind = min(found)
        value = text[start:stop].strip()
        while value.startswith("(") and F._closing_paren(value, 0) == len(value) - 1:
            value = value[1:-1].strip()
        held = holder(value, begin) if value and stop > start else ""
        given = begin == start
        wanted = re.sub(r"\bconst\b", " ", kind).strip()
        if not held or wanted in (held, "auto") or given and holders[held] or F._inside_a_template_pattern(text, begin):
            at = begin + 1
            continue
        spelled = value if re.fullmatch(r"[\w.\s]+", value) or value.endswith(")") and _A_VALUE.match(value) else f"({value})"
        written = f"{spelled}.{INTO}<{wanted}>()"
        text = text[:begin] + written + text[end:]
        at = begin + len(written)
