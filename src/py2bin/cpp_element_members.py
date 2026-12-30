"""`people[1].name += "x";` - a member of an element, changed where it stands.

Which operator is meant is read from what the left side is, by name; a member
of an element has none. So it is given one:

    { string &__py2bin_there_1 = people[1].name; __py2bin_there_1 += "x"; }

What is on the right comes first in C++, so where that calls anything it is
worked out ahead: a call may move the elements.
"""

from . import patterns as re

_INDEX = r"\[(?:[^\[\]{};]|\[[^\[\]{};]*\])*\]"
_CHANGED = re.compile(
    rf"(?<=[;{{}}])(\s*)((?:this\s*->\s*)?[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*{_INDEX})*?"
    rf"\s*{_INDEX}(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)+)\s*(<<=|>>=|[-+*/%&|^]=)([^;{{}}]+);"
)


def by_a_name(text: str, F) -> str:
    bare = F._without_literals(text)
    if "]" not in bare:
        return text
    names = {head.group(2) for head in F._CLASS_HEAD.finditer(bare)}
    names |= {head.group(1) for head in re.finditer(r"\btypedef\b[^;{}]*?\b([A-Za-z_]\w*)\s*;", bare)}
    edits, count = [], 0
    for one in _CHANGED.finditer(bare):
        target = text[one.start(2): one.end(2)].strip()
        value = text[one.start(4): one.end(4)].strip()
        around = bare[one.start(4): one.end(4)]
        if around.count("(") != around.count(")") or F._inside_a_template_pattern(text, one.start(2)):
            continue
        mine = re.match(r"this\s*->\s*", target)
        owner = F._enclosing_class(text, one.start(2)) if mine is not None else None
        read = (
            F._deduced_type(f"__py2bin_me->{target[mine.end():]}", f"{text}\n{owner} *__py2bin_me;")
            if owner else F._deduced_type(target, text, one.start(2))
        )
        kind = re.sub(r"\b(?:const|volatile|struct)\b|&", " ", read or "").strip()
        if not kind or "*" in kind or kind.split("<")[0].strip() not in names:
            continue
        ahead = ""
        count += 1
        if "(" in around:
            given = re.sub(r"\bconst\b|&", " ", F._deduced_type(value, text, one.start(2)) or "").strip()
            if not given or "auto" in given:
                continue
            if given.endswith("*"):
                given = f"const {given}"
            ahead = f"{given} __py2bin_added_{count} = {value}; "
            value = f"__py2bin_added_{count}"
        name = f"__py2bin_there_{count}"
        edits.append((
            one.start(2), one.end(),
            f"{{ {ahead}{kind} &{name} = {target}; {name} {one.group(3)} {value}; }}",
        ))
    for start, end, fresh in reversed(edits):
        text = text[:start] + fresh + text[end:]
    return text
