"""Which classes let one derived from them use the room at their end.

`struct V { virtual ~V(); char x; }; struct W : V { char y; };` is sixteen
bytes and not twenty-four: `y` stands in the padding after `x`. C++ allows it
where the base is a class C could not have written, and not where it is a
plain struct, whose copy may take the padding along with it. The rule is the
one clang follows on arm64: a base keeps its padding to itself when it is
trivial and has a standard layout.

The C stage is told by `#pragma py2bin spares NAME`, one line for each class
something derives from, and lays out and copies such a base accordingly.
"""

import re
from typing import Any

#: The body `= default` becomes. Not `{ }`, which is what an author writes:
#: a constructor somebody wrote is one that C++ calls not trivial.
BY_DEFAULT = "{\t}"

_ACCESS = re.compile(r"(?<!\w)(public|protected|private)\s*:(?!:)")

#: class -> whether its own body says so, what its members are, its bases,
#: and whether it holds data itself.
_SAID: "dict[str, tuple[bool, list[str], list[str], bool]]" = {}

def _of_its_own(name: str, body: str, level: str, access: str, members: "list[Any]", frontend: Any) -> bool:
    """Whether the body alone makes this a class C could not have written."""

    if re.search(r"(?<!\w)virtual\b", level):
        return True
    # One that copies, moves, assigns or ends by code of its own.
    if re.search(r"~\s*\w+\s*\(\s*(?:void\s*)?\)", level):
        for one in re.finditer(r"~\s*\w+\s*\([^()]*\)[^;{}]*(\{|;)", level):
            if one.group(1) == ";" or not body.startswith(BY_DEFAULT, one.end() - 1):
                return True
    if re.search(rf"\boperator\s*=\s*\(\s*(?:const\s+)?{name}\b", level):
        return True
    built = plainly = False
    for one in re.finditer(rf"(?<![\w~.>]){name}\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)[^;{{}}]*(\{{|;)", level):
        built = True
        if re.match(rf"\s*(?:const\s+)?{name}\s*(?:const\s*)?&", one.group(1)):
            return True
        if one.group(1).strip() in ("", "void") and body.startswith(BY_DEFAULT, one.end() - 1):
            plainly = True
    if built and not plainly:
        return True
    data = [(named, spelled) for named, spelled in members]
    if any("&" in str(spelled) for _named, spelled in data):
        return True
    # A value given where the member is declared, or members of two accesses.
    seen: "set[str]" = set()
    at = 0
    held = access
    pieces = []
    for one in _ACCESS.finditer(level):
        pieces.append((held, level[at: one.start()]))
        held, at = one.group(1), one.end()
    pieces.append((held, level[at:]))
    names = {named for named, _spelled in data}
    for held, piece in pieces:
        for statement in re.split(r";|\{[^{}]*\}", piece):
            statement = statement.strip()
            if re.match(r"(?:static|typedef|using|friend|enum|struct|class|template)\b", statement):
                continue
            here = [one for one in names if re.search(rf"(?<!\w){re.escape(one)}\s*(?:$|[=,\[:])", statement)]
            if here and "(" not in statement.split("=")[0]:
                seen.add(held)
                if "=" in statement:
                    return True
    return len(seen) > 1


def noted(text: str, frontend: Any) -> None:
    """Read what each class of the text says, before its body is taken apart."""

    _SAID.clear()
    code = frontend._without_literals(text)
    if frontend._INHERITS.search(code) is None:
        return
    for one in frontend._CLASS_HEAD.finditer(code):
        try:
            shut = frontend._matching(code, one.end() - 1)
        except ValueError:
            continue
        name, body = one.group(2), code[one.end(): shut - 1]
        level = frontend._at_its_own_level(body)
        members = frontend._CLASS_MEMBERS.get(name, [])
        statics = {
            each.group(1) for each in re.finditer(r"\bstatic\b[^;(){}]*?(\w+)\s*(?:=[^;]*|\[[^;]*)?;", level)
        }
        members = [each for each in members if each[0] not in statics]
        brace_given = any(
            re.search(rf"(?<!\w){re.escape(named)}\s*(?:\[[^\]]*\]\s*)?\{{", level) for named, _spelled in members
        )
        _SAID[name] = (
            brace_given or _of_its_own(
                name, body, level, "private" if one.group(1) == "class" else "public", members, frontend
            ),
            [str(spelled) for _named, spelled in members],
            frontend._bases_of(one),
            bool(members),
        )


def _not_plain(name: str, seen: "tuple[str, ...]" = ()) -> bool:
    if name not in _SAID or name in seen:
        return False
    own, members, bases, _data = _SAID[name]
    if own:
        return True
    seen = (*seen, name)
    if any(_not_plain(base, seen) for base in bases):
        return True
    # Data in more than one class of the line.
    if (_SAID[name][3] + sum(_holds_data(base) for base in bases)) > 1:
        return True
    for spelled in members:
        if "*" in spelled:
            continue
        words = re.findall(r"[A-Za-z_]\w*", spelled)
        if words and any(_not_plain(word, seen) for word in words):
            return True
    return False


def _holds_data(name: str) -> bool:
    if name not in _SAID:
        return False
    return _SAID[name][3] or any(_holds_data(base) for base in _SAID[name][2])


def told(classes: "dict[str, Any]") -> str:
    """The lines for the C stage: each class derived from that spares its end."""

    bases: "list[str]" = []
    for found in classes.values():
        for base in [found.base, *found.mixins]:
            if base and base not in found.virtual_bases and base not in bases:
                bases.append(base)
    return "".join(f"#pragma py2bin spares {base}\n" for base in bases if _not_plain(base))


#: `Base::operator=(other);`, on its own or through `this->`.
_BY_THE_BASE = re.compile(
    r"(?<![\w.>:])(?:this\s*->\s*|\(\s*\*\s*this\s*\)\s*\.\s*)?"
    r"([A-Za-z_]\w*)(\s*<[^;{}()]*>)?\s*::\s*operator\s*=\s*\("
)


def by_the_assignment_written_for_it(text: str, frontend: Any) -> str:
    """`Base::operator=(o);` where `Base` writes no assignment of its own.

    C++ writes one for it, which copies `Base` and everything under it. There
    is no function of that name here, so the part of the object that is the
    base is assigned as an object of that class is.
    """

    code = frontend._without_literals(text)
    if _BY_THE_BASE.search(code) is None:
        return text
    own: "dict[str, int]" = {}
    for name, opens, closes, _inherits in frontend._class_definitions(code):
        own[name] = len(re.findall(
            r"\boperator\s*=\s*\(", frontend._at_its_own_level(code[opens + 1: closes - 1])
        ))
    for one in reversed(list(_BY_THE_BASE.finditer(code))):
        written = own.get(one.group(1), 1)
        if written == 1:
            # The one there is, which is called by its name.
            continue
        ends = frontend._closing_paren(code, one.end() - 1)
        if ends < 0:
            continue
        base = one.group(1) + (one.group(2) or "")
        given = text[one.end(): ends].strip()
        if written:
            # Several, chosen by what is handed over: another object of the
            # class whose assignment this is, or a value as it stands.
            named = re.fullmatch(r"(?:(?:std\s*::\s*)?move\s*\(\s*)?(\w+)\s*\)?", given)
            if named is None or re.search(
                rf"\boperator\s*=\s*\([^(){{}};]*&\s*{named.group(1)}\s*\)[^;{{}}]*\{{(?!.*\boperator\s*=\s*\()",
                code[: one.start()], re.S,
            ) is None:
                if code[: one.start()].rstrip()[-1:] in ("{", "}", ";") and code[ends + 1:].lstrip()[:1] == ";":
                    text = (
                        f"{text[:one.start()]}{{ {base} &__base_here = *this; __base_here = {given}; }}"
                        f"{text[ends + 1:]}"
                    )
                continue
        taken = re.fullmatch(r"((?:std\s*::\s*)?move)\s*\((.*)\)", given, re.S)
        if taken is not None:
            other = f"{taken.group(1)}(*(({base} *)&{taken.group(2).strip()}))"
        else:
            other = f"(*(({base} *)&{given}))"
        text = f"{text[:one.start()]}(*(({base} *)this)) = {other}{text[ends + 1:]}"
    return text
