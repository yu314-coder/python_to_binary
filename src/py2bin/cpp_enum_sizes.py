"""`enum class Color : unsigned char`: how much room an enumeration takes.

The type written after the colon is how big one is, whether it is signed and
what a value put in it is cut to. The passes that read an enumeration read
its name and then its brace, so the type is taken off here and kept by name,
and written back into the C, which says it the same way:

    enum Color : unsigned char { Red = 1, Blue = 8 };
"""

from . import patterns as re

_STATED = re.compile(
    r"(?<![\w.>])enum\s+(?:class\s+|struct\s+)?([A-Za-z_]\w*)\s*"
    r"(:\s*(?!:)((?:[A-Za-z_]\w*\s*::\s*)*[A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)*)\s*)(?=[{;])"
)
_WRITTEN = re.compile(r"(?<![\w.>])enum\s+([A-Za-z_]\w*)\s*(?=\{)")

#: Each one's name and the type it is kept as, for the unit being translated.
_KEPT: "dict[str, str]" = {}


#: Those that state no type and hold a value no `int` does, with what they are.
_WIDER: "dict[str, str]" = {}
_A_BODY = re.compile(r"(?<![\w.>])enum\s+(?:class\s+|struct\s+)?([A-Za-z_]\w*)\s*\{([^{}]*)\}")


def as_a_number(name: str, F) -> str:
    """What an enumerator of `name` is in arithmetic, which is no enumeration."""

    kind = F._the_number_it_is(_KEPT.get(name) or _WIDER.get(name) or "int", "")
    return "int" if kind in ("_Bool", "bool") else F._usual_arithmetic(kind, kind) or "int"


def as_it_is_kept(name: str, F) -> str:
    """The type stated for it, which a form may take as it is."""

    return F._the_number_it_is(_KEPT[name], "") if name in _KEPT else as_a_number(name, F)


def _plain(spelled: str, bare: str) -> str:
    """The type with the names a program gave it read through."""

    spelled = " ".join(spelled.split())
    for _round in range(8):
        last = re.sub(r"^.*::\s*", "", spelled)
        found = re.search(
            rf"\busing\s+{re.escape(last)}\s*=\s*([^;{{}}()]+);"
            rf"|\btypedef\s+([^;{{}}()]*?)\s*\b{re.escape(last)}\s*;", bare
        )
        if found is None:
            return last
        spelled = " ".join((found.group(1) or found.group(2)).split())
    return spelled


def taken_off(text: str, F) -> str:
    _KEPT.clear()
    _WIDER.clear()
    _AS_INTS.clear()
    bare = F._without_literals(text)
    for one in _A_BODY.finditer(bare):
        large = [
            int(digits, 0) for digits in re.findall(r"(?<![\w.])(0[xX][0-9a-fA-F]+|[1-9]\d*)[uUlL]*\b", one.group(2))
            if int(digits, 0) > 0x7FFFFFFF
        ]
        if large and not re.search(r"=\s*-", one.group(2)):
            _WIDER[one.group(1)] = "unsigned int" if max(large) <= 0xFFFFFFFF else (
                "unsigned long long" if F._UNIT_TARGET.startswith("windows") else "unsigned long"
            )
        elif re.search(r"\b1[uU]\s*<<\s*31\b", one.group(2)):
            _WIDER[one.group(1)] = "unsigned int"
    for one in reversed(list(_STATED.finditer(bare))):
        name, kind = one.group(1), _plain(one.group(3), bare)
        kind = {"bool": "_Bool"}.get(kind, kind)
        if _KEPT.setdefault(name, kind) != kind:
            raise F.CppTranslationError(
                "<c++>", text.count("\n", 0, one.start()) + 1,
                f"two enumerations are called {name}, one kept as {kind} and one "
                f"as {_KEPT[name]}; py2bin tells them apart by name here, so give "
                f"one another name",
            )
        text = f"{text[:one.start(2)].rstrip()} {text[one.end(2):]}"
    return underneath(text)


_UNDERNEATH = re.compile(
    r"(?<![\w.>])(?:typename\s+)?(?:std\s*::\s*)?underlying_type"
    r"(?:_t\s*<\s*([A-Za-z_][\w:]*)\s*>|\s*<\s*([A-Za-z_][\w:]*)\s*>\s*::\s*type\b)"
)
_SCOPED = re.compile(r"\benum\s+(?:class|struct)\s+([A-Za-z_]\w*)")

#: The enumerations with a scope and no type stated, which are kept as ints.
_AS_INTS: "set[str]" = set()


def underneath(text: str) -> str:
    """`std::underlying_type_t<Color>` as the type it is."""

    if "underlying_type" not in text:
        return text
    _AS_INTS.update(set(_SCOPED.findall(text)) - set(_KEPT))

    def one(match) -> str:
        name = re.sub(r"^.*::", "", match.group(1) or match.group(2))
        # One of a template's own is asked again once its copies are written.
        return _KEPT.get(name) or (
            "int" if name in _AS_INTS else f"underlying_type_t<{match.group(1) or match.group(2)}>"
        )

    # A cast to one, which was no cast to read until the type was known.
    text = re.sub(
        r"\bstatic_cast\s*<\s*" + _UNDERNEATH.pattern + r"\s*>\s*(?=\()",
        lambda match: match.group(0) if one(match).startswith("underlying")
        else f"({one(match)})", text,
    )
    return _UNDERNEATH.sub(one, text)


def given_back(written: str, F) -> str:
    kinds = {**_WIDER, **_KEPT}
    if not kinds:
        return written
    return F._map_code(written, lambda part: _WRITTEN.sub(
        lambda one: f"enum {one.group(1)} : {kinds[one.group(1)]} "
        if one.group(1) in kinds else one.group(0),
        part,
    ))
