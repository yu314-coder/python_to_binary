"""`string(day)` where `day` says how it becomes a string.

    std::string(day); (std::string)day; static_cast<std::string>(day);

Each is a call of the class's own `operator std::string()`. Read as building
a string from a `Day`, no constructor took one. Written as the call it is:

    day.operator string()
"""

from . import patterns as re

_SAYS = re.compile(r"\boperator\s+((?:const\s+)?[A-Za-z_]\w*)\s*\(\s*\)")
_A_PLACE = re.compile(
    r"[A-Za-z_]\w*(?:\s*(?:(?:\.|->)\s*[A-Za-z_]\w*|\[[^\[\]]*\]))*"
)


def as_calls(text: str, F) -> str:
    if "operator" not in text:
        return text
    bare = F._without_literals(text)
    classes = {head.group(2) for head in F._CLASS_HEAD.finditer(bare)}
    says: "dict[str, set[str]]" = {}
    for one in _SAYS.finditer(bare):
        kind = one.group(1).replace("const ", "").strip()
        around = F._enclosing_class(text, one.start())
        if kind in classes and around is not None:
            says.setdefault(kind, set()).add(around)
    if not says:
        return text
    kinds = "|".join(sorted(map(re.escape, says)))
    asked = re.compile(
        rf"(?<![\w.>~])(?:static_cast\s*<\s*({kinds})\s*>\s*\(|({kinds})\s*\(|\(\s*({kinds})\s*\)\s*(?=[A-Za-z_]))"
    )
    for one in reversed(list(asked.finditer(bare))):
        kind = one.group(1) or one.group(2) or one.group(3)
        if one.group(3):
            place = _A_PLACE.match(bare, one.end())
            # `(string)day.name()` converts what the call answers.
            if place is None or bare[place.end():].lstrip()[:1] in ("(", "{") or (
                bare[place.end():].lstrip()[:2] in ("::", "->", "++", "--")
            ):
                continue
            value, ends = text[one.end(): place.end()], place.end()
        else:
            shut = F._closing_paren(bare, one.end() - 1)
            if shut < 0:
                continue
            value, ends = text[one.end(): shut].strip(), shut + 1
            if _A_PLACE.fullmatch(value) is None:
                continue
        held = F._deduced_type(value.strip(), text, one.start()) or ""
        if "*" in held or F._class_named(held.replace("&", " ")) not in says[kind]:
            continue
        text = f"{text[:one.start()]}{value.strip()}.operator {kind}(){text[ends:]}"
    return text


#: `*v[0].p`: what a member of an element points at, by the member's class.
_A_MEMBER_OF_AN_ELEMENT = re.compile(
    r"\*\s*(?=([A-Za-z_]\w*(?:\s*(?:(?:\.|->)\s*[A-Za-z_]\w*|\[[^\[\]]*\]))*"
    r"\s*\[[^\[\]]*\]\s*(?:\.|->)\s*[A-Za-z_]\w*)(?!\w|\s*(?:\.|->|\[|\(|::|\+\+|--)))"
)


def followed(text: str, F) -> str:
    """`*v[0].p` as `v[0].p.operator*()`, where `p` is an object that says so."""

    if "operator" not in text:
        return text
    bare = F._without_literals(text)
    follows = {
        F._enclosing_class(text, one.start())
        for one in re.finditer(r"\boperator\s*\*\s*\(\s*\)", bare)
    } - {None}
    if not follows:
        return text
    for one in reversed(list(_A_MEMBER_OF_AN_ELEMENT.finditer(bare))):
        ahead = bare[: one.start()].rstrip()
        # A product, or a type: only what no operand stands in front of.
        if ahead[-1:].isalnum() or ahead[-1:] in ("_", ")", "]", ">", "*", '"', "'"):
            if re.search(r"(?<!\w)(?:return|throw|else|do|case|co_return)$", ahead) is None and (
                re.search(r"(?<![\w)\]])>$|>>$|[^\w]\s>$", ahead) is None
            ):
                continue
        place = text[one.end(): one.end(1)]
        held = F._deduced_type(place.strip(), text, one.start()) or ""
        if "*" in held or F._class_named(held.replace("&", " ")) not in follows:
            continue
        text = f"{text[:one.start()]}{place}.operator*(){text[one.end(1):]}"
    return text
