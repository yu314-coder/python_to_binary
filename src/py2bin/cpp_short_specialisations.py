"""`template <> int size(double v)`: a specialisation that leaves its arguments out.

C++ works out which copy is meant from the parameters. Read without that, the
function was one of its own that no call ever chose: every call went to the
template, and the program printed what the template answers. Written out here
as `template <> int size<double>(double v)`, which is read as it says.
"""

from . import patterns as re

_SHORT = re.compile(r"\btemplate\s*<\s*>\s*(?=[^;{}()=]*?(?<![\w:])([A-Za-z_]\w*)\s*\()")


def _spelled(parameter: str) -> str:
    """A parameter's type, its name and default left off, spaced one way."""

    held = parameter.split("=", 1)[0].strip()
    named = re.match(r"(.*[\s*&>])([A-Za-z_]\w*)$", held, re.S)
    if named is not None and named.group(2) not in (
        "int", "char", "long", "short", "double", "float", "bool", "unsigned", "signed", "const",
        "wchar_t", "void",
    ) and re.search(r"[A-Za-z_]", re.sub(r"\b(?:const|volatile|typename|struct|class)\b", " ", named.group(1))):
        held = named.group(1)
    held = re.sub(r"\bstd\s*::\s*", "", held)
    held = re.sub(r"\s+", " ", re.sub(r"\s*([*&<>,])\s*", r"\1", held)).strip()
    # `const T &` and `T const &` are one type.
    return re.sub(r"^([\w:<>,]+) const\b", r"const \1", held)


def with_their_arguments(text: str, filename: str, F) -> str:
    code = F._without_literals(text)
    found = list(_SHORT.finditer(code))
    if not found:
        return text
    for one in reversed(found):
        name = one.group(1)
        opens = code.index("(", one.end() + code[one.end():].index(name) + len(name) - 1)
        head = code[one.end(): opens]
        if "<" in head.rsplit(name, 1)[1] or re.search(r"\b(?:struct|class|operator)\b", head):
            continue
        closes = F._closing_paren(code, opens)
        if closes < 0:
            continue
        given = [_spelled(part) for part in F._split_arguments(text[opens + 1: closes]) if part.strip()]
        chosen: "list[list[str]]" = []
        for primary in re.finditer(
            rf"\btemplate\s*<([^<>]+(?:<[^<>]*>[^<>]*)*)>\s*[^;{{}}()=]*?(?<![\w:]){re.escape(name)}\s*\(", code
        ):
            ends = F._closing_paren(code, primary.end() - 1)
            names = [re.findall(r"[A-Za-z_]\w*", part.split("=")[0])[-1] for part in F._split_arguments(primary.group(1))]
            if ends < 0 or "..." in primary.group(1):
                continue
            wanted = [_spelled(part) for part in F._split_arguments(text[primary.end(): ends]) if part.strip()]
            if len(wanted) != len(given):
                continue
            pattern, seen = "", set()
            for part in re.split(r"\b(" + "|".join(map(re.escape, names)) + r")\b", "\x01".join(wanted)):
                if part in names:
                    pattern += f"(?P=t_{part})" if part in seen else f"(?P<t_{part}>[^\x01]+?)"
                    seen.add(part)
                else:
                    pattern += re.escape(part)
            made = re.fullmatch(pattern, "\x01".join(given))
            if made is not None and seen == set(names):
                answer = [made.group(f"t_{each}") for each in names]
                # `const T &` over `const char *const &`: the outer const is the pattern's.
                if answer not in chosen:
                    chosen.append(answer)
        if len(chosen) != 1:
            raise F.CppTranslationError(
                filename, F._line_of(text, one.start()),
                f"cannot tell which copy `template <> ... {name}(...)` stands for; write its "
                f"arguments after the name, `{name}<type>(...)`",
            )
        at = opens - (len(head) - len(head.rstrip()))
        text = f"{text[:at]}<{', '.join(chosen[0])}>{text[opens:]}"
        code = F._without_literals(text)
    return text
