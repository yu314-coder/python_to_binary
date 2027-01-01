"""`return k ? k : throw runtime_error("no");` - a throw where a value goes.

It answers nothing, so the other arm is the value, and the test comes first:

    { if (!(k)) throw runtime_error("no"); return k; }

Only where the choice is the whole of what is returned, declared with or
assigned: a throw anywhere else in an expression stays refused by name.
"""

from . import patterns as re

_CHOSEN = re.compile(r"(?<=[;{})])(\s*)((?:return\b|(?:[A-Za-z_][\w:<>,\s*&.\[\]]*?|[A-Za-z_][\w.\[\]]*->[\w.\[\]]+)\s*=(?!=))\s*)([^;{}]*\?[^;{}]*\bthrow\b[^;{}]*);")


def tested_first(text: str, F) -> str:
    if "throw" not in text or "?" not in text:
        return text
    bare = F._without_literals(text)
    edits = []
    for one in _CHOSEN.finditer(bare):
        begins = one.start(3)
        level = F._outside_brackets(one.group(3))
        asks = level.find("?")
        if asks < 0 or level.count("?") != 1:
            continue
        parts = re.search(r"(?<!:):(?!:)", level[asks:])
        if parts is None or re.search(r"[,]", level):
            continue
        middle = begins + asks + parts.start()
        test = text[begins: begins + asks].strip()
        first = text[begins + asks + 1: middle].strip()
        second = text[middle + 1: one.end(3)].strip()
        if first.startswith("throw") == second.startswith("throw"):
            continue
        thrown, value = (first, second) if first.startswith("throw") else (second, first)
        test = test if first.startswith("throw") else f"!({test})"
        ahead = bare[: one.start()].rstrip()
        head = text[one.start(2): one.end(2)]
        if head.startswith("return"):
            fresh = f"{{ if ({test}) {{ {thrown}; }} {head}{value}; }}"
        elif ahead.endswith((")", ":")):
            continue  # the body of an `if`, which one statement is
        else:
            fresh = f"if ({test}) {{ {thrown}; }} {head}{value};"
        edits.append((one.start(2), one.end(), fresh))
    for start, end, fresh in reversed(edits):
        text = text[:start] + fresh + text[end:]
    return text
