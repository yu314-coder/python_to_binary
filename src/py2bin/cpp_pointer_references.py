"""References to pointers, declared in a function.

    for (auto &shape : shapes)        Shape **shape__at = &(shapes[i]);
        shape = shape->next;    ->    (*shape__at) = (*shape__at)->next;

A reference is carried as a pointer to what it names. To a pointer it is a
pointer to a pointer, and every use of the name is what that reaches.
"""

from __future__ import annotations

from typing import Any

from . import patterns as re

_DECLARED = re.compile(
    r"(?<=[;{}])(\s*)((?:const\s+)?(?:struct\s+)?(?:(?:unsigned|signed|long|short)\s+)*[A-Za-z_]\w*"
    r"(?:\s*<[^;{}()=]*>)?(?:\s+const)?(?:\s*\*\s*(?:const\b)?)+)\s*&&?\s*([A-Za-z_]\w*)\s*=(?!=)"
)


def followed(text: str, F: Any) -> str:
    """The text with each such name written as what it reaches."""

    at = 0
    while True:
        code = F._without_literals(text)
        found = _DECLARED.search(code, at)
        if found is None:
            return text
        at = found.end()
        kind, name = found.group(2), found.group(3)
        if kind.split()[0] in F._NOT_A_TYPE - {"const", "struct"}:
            continue
        around = F._braces_open_at(code, found.start(2))
        ends = code.find(";", found.end())
        if not around or ends < 0 or F._OPENS_DECLARATIONS.match(
            code[F._statement_start(code, around[-1]): around[-1]]
        ):
            continue
        try:
            shut = F._matching(code, around[-1])
        except ValueError:
            continue
        value = text[found.end(): ends].strip()
        scope = text[ends + 1: shut]
        if re.search(rf"[\w*&>]\s*[*&\s]\s*{name}\s*(?:[;=,)\[]|:(?!:))", re.sub(
            rf"(?:\breturn\b|\bdelete\b|\bthrow\b|\belse\b|\bcase\b|[=(,!]|&&|\|\||[-+/%<>]\s)\s*[*&]*\s*{name}\b", " ;", F._without_literals(scope)
        )):
            # Declared again further in: another thing by the same name.
            continue
        plain = re.sub(r"\*\s*const\s*$", "*", kind).strip()
        if _is_a_value(value, text, found.start(2), F):
            text = f"{text[: found.start(2)]}{plain} {name} = {value}{text[ends:]}"
            continue
        reached = f"{name}__at"
        said = F._map_code(
            scope, lambda part: re.sub(rf"(?<![\w.])(?<!->){name}\b(?!\s*::)", f"(*{reached})", part)
        )
        text = f"{text[: found.start(2)]}{plain} *{reached} = &({value});{said}{text[shut:]}"


def _is_a_value(value: str, text: str, at: int, F: Any) -> bool:
    """Whether what the reference is given has no place of its own: `make()`."""

    value = value.strip()
    while value.startswith("(") and F._closing_paren(F._without_literals(value), 0) == len(value) - 1:
        value = value[1:-1].strip()
    if re.match(r"&|new\b|nullptr\b|0\b|NULL\b|\(\s*(?:const\s+)?[\w\s]+\*\s*\)", value):
        return True
    if value.startswith("*") or not value.endswith(")"):
        return False
    return not getattr(F._deduced_type(value, text, at), "answers_a_reference", False)
