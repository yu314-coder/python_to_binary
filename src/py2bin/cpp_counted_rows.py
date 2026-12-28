"""How many rows `int n[][3] = {1, 2, 3, 4}` has: two, and not four.

An array whose first extent is left out has as many elements as its list
fills. Where every element is in braces of its own that is the number of
values written; where the braces are left out, each element takes as many
values as it has room for. The number is written into the declaration here,
so that a loop over the array, `size()` and the array itself all read one.
"""

from __future__ import annotations

from . import patterns as re

_OPEN = re.compile(
    r"(?<![\w.])([A-Za-z_]\w*)\s*\[(\s*)\]((?:\s*\[[^\[\]]*\])*)\s*(?:=\s*)?(\{)"
)
_CHARACTERS = frozenset(
    ("char", "signed char", "unsigned char", "wchar_t", "char8_t", "char16_t", "char32_t")
)
_TEXT = re.compile(r'(?:u8|[LuU])?"')


def counted(text: str, F) -> str:
    if "[" not in text:
        return text
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _OPEN.search(bare, at)
        if found is None:
            return text
        at = found.end()
        number = _rows(text, bare, found, F)
        if number is not None:
            text = f"{text[:found.start(2)]}{number}{text[found.end(2):]}"


def _rows(text: str, bare: str, found, F) -> "int | None":
    """The rows of that one, or None where the values written are the rows."""

    try:
        shut = F._matching(bare, found.start(4))
    except ValueError:
        return None
    values = [
        one.strip() for one in F._split_arguments(text[found.end(4): shut - 1]) if one.strip()
    ]
    if all(one.startswith("{") for one in values):
        return None
    begins = max(bare.rfind(one, 0, found.start()) for one in ";{}(") + 1
    spelled = re.sub(
        r"\b(?:static|const|constexpr|inline|volatile|struct|thread_local|extern)\b|#[^\n]*|\b\w+\s*::",
        " ", bare[begins: found.start()],
    )
    kind = " ".join(spelled.split())
    if not kind or kind.split()[0] in ("return", "new", "delete", "else", "case", "using"):
        return None
    # `P{1, 2}` is an element with its braces, as `{1, 2}` is.
    values = [re.sub(rf"\A{re.escape(kind)}\s*(?=\{{)", "", one) for one in values]
    inner = []
    for one in re.findall(r"\[([^\[\]]*)\]", found.group(3)):
        size = F._folded_integer(one.strip(), text, found.start())
        if size is None or size < 1:
            return None
        inner.append(size)
    if kind in _CHARACTERS and inner and any(_TEXT.match(one) for one in values):
        inner.pop()  # a text fills a row of characters by itself
    written = [
        one for one in values if _is_a_number_or_text(one, text, found.start(), F)
    ]
    # `P all[] = {first, second}`: elements already made, one value to each.
    each, plain = _values_of_one(kind, text, F, ()) if written else (1, True)
    if each != 1 and (
        each is None
        or any(one not in written and not one.startswith("{") for one in values)
        or not plain and len(written) != len(values)
    ):
        _refuse(found.group(1), F)
    if each > 1:
        inner.append(each)
    if not inner:
        return None
    rows = F._rows_of_a_list(values, inner)
    if rows is None:
        _refuse(found.group(1), F)
    return len(rows)


def _refuse(name: str, F):
    raise F.CppTranslationError(
        "<c++>", 0,
        f"how many elements `{name}[]` has is not something py2bin can count from its "
        "list, whose elements have no braces of their own; write the number between "
        "the brackets, or each element in braces",
    )


def _is_a_number_or_text(value: str, text: str, at: int, F) -> bool:
    if value.startswith("{"):
        return False
    if F._A_LITERAL_VALUE.match(value):
        return True
    held = F._deduced_type(value, text, at)
    if held is None:
        return False
    plain = re.sub(r"\b(?:const|volatile)\b|&", " ", held)
    return "*" in plain or all(word in F._ARITHMETIC_WORDS for word in plain.split())


def _values_of_one(kind: str, text: str, F, seen: tuple) -> "tuple[int | None, bool]":
    """How many values fill one of these with every brace left out.

    One for a number, a pointer and a class with a constructor; a plain
    struct has those of each member. And whether each member is a single
    value: one that is a struct or an array itself may have its own braces
    written, and then takes one where it would have taken several. None
    where a member's room could not be read.
    """

    if "*" in kind or kind in seen:
        return 1, True
    meant = _meant(kind, text)
    head = F._class_body_of(text, meant)
    if head is not None:
        if F._has_a_constructor(text, head):
            return 1, True
        if (head.group(3) or "").strip():
            return None, False
        begins = head.end()
    else:
        begins = _unnamed(meant, text, F)
        if begins is None:
            return 1, True
    inside = text[begins: F._matching(F._without_literals(text), begins - 1) - 1]
    level = F._at_its_own_level(F._without_literals(inside))
    _given, shared = F._members_given_and_shared(inside)
    total, plain = 0, True
    for name, spelled in F._members_declared(inside):
        if name in shared:
            continue
        held = " ".join(re.sub(r"\b(?:const|volatile|struct)\b", " ", spelled).split())
        each, simple = _values_of_one(held, text, F, (*seen, kind))
        if each is None:
            return None, False
        if getattr(spelled, "array", 0):
            simple = False
            bounds = re.search(rf"(?<![\w.>:]){re.escape(name)}\s*((?:\[[^\]]*\]\s*)+)", level)
            for one in re.findall(r"\[([^\]]*)\]", bounds.group(1)) if bounds else ("",):
                size = F._folded_integer(one.strip(), text, begins)
                if size is None:
                    return None, False
                each *= size
            if held in _CHARACTERS:
                return None, False  # a text would fill it by itself
        total += each
        plain = plain and simple and each == 1
    return total or None, plain


def _unnamed(kind: str, text: str, F) -> "int | None":
    """Where the body of `typedef struct { ... } T;` begins, asked of `T`."""

    bare = F._without_literals(text)
    for head in re.finditer(r"(?<!\w)typedef\s+(?:struct|class)\s*(?:[A-Za-z_]\w*\s*)?\{", bare):
        ends = F._matching(bare, head.end() - 1)
        if re.match(rf"\s*(?:[^;{{}}]*[,\s])?{re.escape(kind)}\s*[,;]", bare[ends:]):
            return head.end()
    return None


def _meant(kind: str, text: str) -> str:
    """The class another name for one stands for."""

    for _again in range(4):
        named = re.search(
            rf"(?<!\w)(?:using\s+{re.escape(kind)}\s*=\s*(?:struct\s+)?([A-Za-z_]\w*)\s*;"
            rf"|typedef\s+(?:struct\s+)?([A-Za-z_]\w*)\s+{re.escape(kind)}\s*;)", text,
        )
        if named is None:
            return kind
        kind = named.group(1) or named.group(2)
    return kind
