"""`c + name` and `'(' + name`: a character, or text, in front of a string.

C++ has a free `operator+(char, const string &)`; the shipped string has the
members only, whose receiver is the string. So the left side is written as
the string it is taken for - `string(1, c) + name` - and what is left is the
member every pass knows.
"""

from . import patterns as re

_LEFT = re.compile(r"(?<![\w.>)\]])([A-Za-z_]\w*)\s*\+(?![+=])")
_BINDS_FIRST = re.compile(r"(?:[-+*/%.]|->|\boperator)\s*$")


def _the_text_kinds(text: str) -> "dict[str, str]":
    """Each shipped string in the unit, by the character it is made of."""

    return {
        letter: owner
        for owner, letter in (("string", "char"), ("wstring", "wchar_t"))
        if f"{owner} operator+({letter} __s_c)" in text
    }


def as_strings(text: str, F) -> str:
    kinds = _the_text_kinds(text)
    if not kinds:
        return text
    bare = F._without_literals(text)
    named = {
        name for name in re.findall(r"\b(?:char|wchar_t|auto)\b[\s*&]*(?:const\s+)?([A-Za-z_]\w*)", bare)
        if not name.startswith("__")
    }
    edits = [
        (one.start(1), one.end(1), one.end()) for one in _LEFT.finditer(bare)
        if one.group(1) in named
    ]
    offset = 0
    for kind, part in F._split_literals(text):
        if kind == "literal" and part.rstrip().endswith("'"):
            after = re.match(r"\s*\+(?![+=])", text[offset + len(part): offset + len(part) + 40])
            if after is not None:
                edits.append((offset, offset + len(part), offset + len(part) + after.end()))
        offset += len(part)
    for start, end, right in sorted(edits, reverse=True):
        if _BINDS_FIRST.search(bare[max(0, start - 20): start]):
            continue
        close = F._right_operand(text, right, "+")
        if close < 0:
            continue
        taken = F._deduced_type(text[right:close].strip(), text, start) or ""
        owner = F._class_named(taken.replace("&", " "))
        if "*" in taken or owner not in kinds.values():
            continue
        spelled = text[start:end].strip()
        if spelled.endswith("'"):
            read = "wchar_t" if spelled.startswith("L") else "char"
        else:
            read = F._deduced_type(spelled, text, start) or ""
        plain = " ".join(re.sub(r"\b(?:const|volatile)\b|&", " ", read).split())
        if kinds.get(plain) == owner:
            made = f"{owner}(1, {spelled})"
        elif kinds.get(plain.replace("*", "").strip()) == owner and plain.count("*") == 1:
            made = f"{owner}({spelled})"
        else:
            continue
        text = f"{text[:start]}{made}{text[end:]}"
    return text
