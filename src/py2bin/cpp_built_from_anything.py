"""A class whose constructor is a template, in the places one is built.

    struct Any { template <class T> Any(T v); };      Any a(3), b('c');

Which copy of the constructor is meant is read from what each one is given, so
each is declared by itself; and a value handed to a function that takes one is
said to be the construction it is.
"""

from . import patterns as re

_NAME = r"[A-Za-z_]\w*"
_ANGLES = r"(?:\s*<(?:[^<>;{}()]|<(?:[^<>;{}()]|<[^<>;{}()]*>)*>)*>)?"


def _kinds(bare: str, F) -> "set[str]":
    """The classes with a constructor that is a template."""

    found = set()
    for head in F._CLASS_HEAD.finditer(bare):
        name = head.group(2)
        if name.startswith("__"):
            continue
        inside = bare[head.end(): F._matching(bare, head.end() - 1)]
        if re.search(rf"\btemplate\s*<[^;{{}}]*>\s*(?:(?:explicit|constexpr|inline)\s+)*{name}\s*\(", inside):
            found.add(name)
    return found


def declared_apart(text: str, F) -> str:
    """`Any a(3), b('c');` as two declarations."""

    bare = F._without_literals(text)
    if "template" not in bare or not (kinds := _kinds(bare, F)):
        return text
    declares = re.compile(
        rf"(?<=[;{{}}])(\s*)((?:(?:static|const|constexpr)\s+)*(?:std\s*::\s*)?(?:{'|'.join(sorted(map(re.escape, kinds)))}){_ANGLES}\s+)"
        rf"(?={_NAME}\s*[({{=,])"
    )
    edits = []
    for one in declares.finditer(bare):
        called = re.compile(rf"{_NAME}\s*\(").match(bare, one.end())
        if called is not None:
            shut = F._closing_paren(bare, called.end() - 1)
            if shut < 0 or bare[shut + 1:].lstrip()[:1] not in (",", ";"):
                continue  # a function that answers one, and its body
        ends = F._end_of_statement(bare, one.end())
        if ends < 0 or bare[ends - 1: ends] != ";":
            continue
        parts = F._split_at_the_top(bare[one.end(): ends - 1])
        if len(parts) < 2 or not all(re.match(rf"\s*[*&]*\s*{_NAME}\s*(?:$|[=({{\[])", part) for part in parts):
            continue
        at, said = one.end(), []
        for part in parts:
            said.append(f"{one.group(2).strip()} {text[at: at + len(part)].strip()};")
            at += len(part) + 1
        edits.append((one.start(2), ends, " ".join(said)))
    for start, end, fresh in reversed(edits):
        text = text[:start] + fresh + text[end:]
    return text


def takes_one(bare: str, kinds: "set[str]", F) -> "dict[str, dict[int, str]]":
    """For each function not overloaded, which of its parameters is one."""

    found: "dict[str, dict[int, str] | None]" = {}
    for one in re.finditer(rf"(?<![\w.>~:])(?:{_NAME}{_ANGLES}[\s*&]+|::\s*)({_NAME})\s*\(", bare):
        name = one.group(1)
        shut = F._closing_paren(bare, one.end() - 1)
        if shut < 0 or one.group(0).split()[0] in ("return", "new", "else", "throw", "delete"):
            continue
        if re.compile(r"\s*(?:const\s*)?(?:noexcept\s*)?(?:override\s*)?(?:->[^;{}]*)?[{;]").match(bare, shut + 1) is None:
            continue
        where = {}
        for index, each in enumerate(F._split_arguments(bare[one.end(): shut])):
            said = re.fullmatch(rf"\s*(?:const\s+)?({_NAME})\s*(?:const\s*)?(?:&&?)?\s*(?:{_NAME})?\s*(?:=.*)?", each, re.S)
            if said is not None and said.group(1) in kinds:
                where[index] = said.group(1)
        if name in found and found[name] != where:
            found[name] = None
        else:
            found.setdefault(name, where)
    return {name: where for name, where in found.items() if where}


def members_begun(bare: str, holder: str, F) -> "list[int]":
    """Where the parenthesis of each `: a('c')` that begins one is."""

    places = []
    names = {
        one.group(1) for one in re.finditer(rf"(?<=[;{{}}:])\s*(?:const\s+)?{re.escape(holder)}\s+({_NAME})\s*;", bare)
    }
    for name in names:
        for one in re.finditer(rf"(?:(?<=[,)])|(?<=\)\s)|(?<=[^:]:)|(?<=:\s))\s*{name}\s*(\()", bare):
            places.append(one.start(1))
    return places
