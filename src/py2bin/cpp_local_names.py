"""A name a function gives a class, for as long as its block lasts.

    { typedef string T; T a = "x"; }      { string a = "x"; }
    { using V = vector<int>; V v; }       { vector<int> v; }

Every pass that builds an object reads the class it is declared with, and a
name that stands for one inside a block was a type C knew and they did not.
One of a number is written out as well, where the text does not define it:
what is printed through `T z` is read by its type.
"""

from __future__ import annotations

from . import patterns as re

_AN_ALIAS = re.compile(
    r"(?<=[;{}])\s*(?:typedef\s+((?:const\s+|struct\s+|class\s+|unsigned\s+|signed\s+|long\s+)*[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?[\s*]*?)"
    r"(?<=[\s*>])([A-Za-z_]\w*)"
    r"|using\s+([A-Za-z_]\w*)\s*=\s*((?:const\s+|struct\s+|class\s+|unsigned\s+|signed\s+|long\s+)*[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?[\s*]*?))\s*;"
)
#: Any type at all, for the names that stand between angle brackets.
_ANY_ALIAS = re.compile(
    r"(?<=[;{}])\s*(?:typedef\s+([^;{}]*?[\s*>)])([A-Za-z_]\w*)"
    r"|using\s+([A-Za-z_]\w*)\s*=\s*([^;{}]*?))\s*;"
)
_NUMBERS = frozenset(
    "bool char wchar_t char16_t char32_t short int long float double unsigned signed "
    "size_t ptrdiff_t int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t "
    "intptr_t uintptr_t".split()
)
_NOT_A_FUNCTION = re.compile(
    r"\b(?:class|struct|union|namespace|enum|extern)\b[^;{}()]*$|=\s*$"
)


def spelled_out(text: str, F, classes=None, inside: bool = False) -> str:
    """The aliases gone and what they stood for in their place.

    With `classes`, those of the classes named there and of nothing else;
    without, those of a class the text defines or a template with its
    arguments. `inside` where the text is a function's body already.
    """

    if "typedef" not in text and "using" not in text:
        return text
    at = len(text) + 1
    while True:
        bare = F._without_literals(text)
        found = None
        for one in _AN_ALIAS.finditer(bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        alias = found.group(2) or found.group(3)
        kind = " ".join((found.group(1) or found.group(4)).split())
        named = re.sub(r"\b(?:const|struct|class)\b|[*]", " ", kind).strip()
        head = named.split("<")[0].strip()
        number = bool(named) and all(word in _NUMBERS for word in named.split())
        if alias == head or head == "typename":
            continue
        if classes is not None:
            if named not in classes and not number:
                continue
        elif not number and "<" not in named and re.search(
            rf"\b(?:class|struct)\s+{re.escape(head)}\b[^;{{}}()]*\{{", bare
        ) is None:
            continue
        opened = _block_around(bare, found.start() + 1)
        if opened < 0:
            if not inside:
                continue
            ends = len(text)
        else:
            if _NOT_A_FUNCTION.search(bare[max(0, opened - 200): opened]):
                continue
            ends = F._matching(bare, opened)
        rest = text[found.end(): ends]
        plain = bare[found.end(): ends]
        if "*" in kind and re.search(rf"\bconst\s+{alias}\b|\b{alias}\s+const\b", plain):
            continue  # it is the pointer that is constant
        if re.search(rf"\b(?:typedef\b[^;{{}}]*|using\s+){alias}\s*[;=]", plain):
            continue
        if number and "*" in kind:
            continue
        if number and re.search(rf"(?<![\w.:>]){alias}\s*\{{|\b(?:unsigned|signed|long)\s+{alias}\b", plain):
            continue
        if number:
            # `T(6)` is a cast, and `unsigned long(6)` is nothing.
            rest = F._map_code(rest, lambda part, a=alias, k=kind: re.sub(
                rf"(?<![\w.:])(?<!->){a}\s*\(\s*\)", lambda _one: f"(({k})0)", part
            ))
            rest = F._map_code(rest, lambda part, a=alias, k=kind: re.sub(
                rf"(?<![\w.:])(?<!->){a}\s*\((?!\s*\*)", lambda _one: f"({k})(", part
            ))
        rest = F._map_code(
            rest,
            lambda part, a=alias, k=kind: re.sub(
                rf"(?<![\w.:])(?<!->){a}\b(?!\s*\()" if "*" in k else rf"(?<![\w.:])(?<!->){a}\b",
                lambda _one: k, part,
            ),
        )
        gone = found.group()
        text = (
            text[: found.start()] + "\n" * gone.count("\n") + rest + text[ends:]
        )


def between_angles(text: str, F) -> str:
    """`using T = decay_t<decltype(a)>; ... is_same_v<T, int>` with what `T`
    is written there.

    A template's copy is made for the type it is given and stands outside
    the block, where the block's own name for the type says nothing: asked
    of `T`, `is_same` compared the name.
    """

    if "typedef" not in text and "using" not in text:
        return text
    at = len(text) + 1
    while True:
        bare = F._without_literals(text)
        found = None
        for one in _ANY_ALIAS.finditer(bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        alias = found.group(2) or found.group(3)
        kind = " ".join((found.group(1) or found.group(4)).split())
        if not kind or re.search(rf"\b{alias}\b|::\s*operator|\(\s*\*\s*\)", kind):
            continue
        opened = _block_around(bare, found.start() + 1)
        if opened < 0 or _NOT_A_FUNCTION.search(bare[max(0, opened - 200): opened]):
            continue
        ends = F._matching(bare, opened)
        edits: "dict[int, int]" = {}
        for angle in re.finditer(r"\b[A-Za-z_]\w*\s*(<)", bare[found.end(): ends]):
            begins = found.end() + angle.start(1)
            shut = F._closing_angle(bare, begins)
            if shut < 0 or shut > ends:
                continue
            for use in re.finditer(rf"(?<![\w.:>]){alias}\b(?!\s*\()", bare[begins: shut]):
                edits[begins + use.start()] = begins + use.end()
        for start in sorted(edits, reverse=True):
            text = f"{text[:start]}{kind}{text[edits[start]:]}"


def _block_around(bare: str, at: int) -> int:
    """The `{` of the block `at` stands in, or -1."""

    depth = 0
    for index in range(at - 1, -1, -1):
        if bare[index] == "}":
            depth += 1
        elif bare[index] == "{":
            if depth == 0:
                return index
            depth -= 1
    return -1
