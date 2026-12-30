"""`x.r` where `r` is a reference member, written from outside the class.

C has no reference, so the member is a pointer; a class's own methods write
`(*this->r)` for it. Everywhere else what reaches the object is an expression,
and which class it is of has to be read - which is asked of the finished C,
where every type is written down.
"""

from . import patterns as re


def followed(whole: str, classes: dict, F) -> str:
    """The finished C, with each such member followed to what it names."""

    held: "dict[str, set[str]]" = {}
    others: "set[str]" = set()
    for name, found in classes.items():
        for member in found.members:
            if member.reference and not name.startswith("__py2bin_lambda_"):
                held.setdefault(member.name, set()).add(name)
            else:
                others.add(member.name)
    if not held:
        return whole
    pattern = re.compile(rf"(\.|->)\s*({'|'.join(map(re.escape, sorted(held)))})\b(?!\s*\()")
    bare = F._without_literals(whole)
    # An object is written as its address where the method it is handed to
    # was read before this: `string__size(&x.name)`.
    edits: "list[tuple[int, int, str]]" = []
    for one in pattern.finditer(bare):
        receiver = F._receiver_before(bare, one.start()).strip()
        start = bare.rfind(receiver, 0, one.start())
        if not receiver or receiver == "this" or start < 0:
            continue
        # `this->r = x.r;` binds one to what the other names.
        ahead = bare[max(0, start - 200): start]
        bound = re.search(r"\bthis\s*->\s*([\w.]+)\s*=\s*$", ahead)
        if bound is not None and re.match(r"\s*;", bare[one.end():]) and (
            bound.group(1).rpartition(".")[2] in held
        ):
            around = bare.rfind("\nstatic", 0, start), bare.rfind("\nvoid", 0, start)
            head = bare[max(0, *around): start]
            of = re.search(r"\(\s*struct\s+(\w+)\s*\*\s*this\b", head)
            if of is not None and any(
                member.name == bound.group(1) and member.reference
                for member in (classes[of.group(1)].members if of.group(1) in classes else ())
            ):
                continue
        kind = F._deduced_type(receiver, bare, one.start())
        name = re.sub(r"\b(?:const|volatile|struct)\b|[&*\s]", "", kind or "")
        if name not in classes:
            if one.group(2) in others or not kind and len(held[one.group(2)]) != 1:
                raise F.CppTranslationError(
                    "<c++>", 0,
                    f"`{receiver}{one.group(1)}{one.group(2)}` may be a reference, and what "
                    f"`{receiver}` is was not read; give it a name of its own first",
                )
            if kind:
                continue
            name = next(iter(held[one.group(2)]))
        if name not in held[one.group(2)]:
            continue
        edits.append((start, start, "(*"))
        edits.append((one.end(), one.end(), ")"))
    for start, _end, fresh in sorted(edits, key=lambda each: -each[0]):
        whole = f"{whole[:start]}{fresh}{whole[start:]}"
    return whole
