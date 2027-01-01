"""Pointers to functions that a lambda captures, given a type with a name.

    int (*step)(int) = twice;            typedef int (*Step)(int);
    auto go = [&](int k) {        ->     Step step = twice;
        return step(k);                  auto go = [&](int k) { ... };
    };

What a lambda captures is a member of the class it becomes, and a member is
declared from the type of what is captured. `int (*step)(int)` has its name in
the middle of its type, so there was no type to read: the name was left out of
what the lambda holds, and the body reached whatever else was called that.
"""

from __future__ import annotations

from typing import Any

from . import patterns as re

_DECLARED = re.compile(
    r"(?<=[;{}(,])(\s*(?:static\s+)?)((?:(?:const|unsigned|signed|long|short|struct)\s+)*"
    r"[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*(?:\s*<(?:[^<>;{}()]|<[^<>;{}()]*>)*>)?(?:\s+const\b)?[\s*&]*)"
    r"\(\s*\*\s*(const\s+)?([A-Za-z_]\w*)\s*((?:\[[^\[\]]*\]\s*)*)\)\s*"
    r"(\((?:[^(){};]|\([^(){};]*\))*\))(?=\s*(?:noexcept\s*)?[;={,)])"
)
_NOT_ONE = {"return", "throw", "new", "delete", "else", "case", "typedef", "using", "sizeof", "goto"}
_A_LAMBDA = re.compile(r"(?<![\w\])])\[[^\[\]]*\]\s*[({]")


def named(text: str, F: Any) -> str:
    """The text with each pointer a lambda captures declared by a named type."""

    if "(*" not in text.replace(" ", "") or _A_LAMBDA.search(text) is None:
        return text
    code = F._without_literals(text)
    changes: "list[tuple[int, int, str]]" = []
    count = 0
    for found in _DECLARED.finditer(code):
        kind = found.group(2)
        if set(re.findall(r"[A-Za-z_]\w*", kind)) & _NOT_ONE:
            continue
        open_ = F._braces_open_at(code, found.start(2))
        around = [
            brace for brace in open_
            if re.match(r"\s*(?:inline\s+)?(?:namespace|extern)\b", code[F._statement_start(code, brace): brace]) is None
        ]
        before = found.start(2)
        region = _where_it_is_seen(code, found, around, F)
        if region is None:
            continue
        begins, ends = region
        lambdas = _A_LAMBDA.search(code[begins:ends])
        if lambdas is None or re.search(
            rf"(?<![\w.]){re.escape(found.group(4))}\b", code[begins + lambdas.start(): ends]
        ) is None:
            continue
        # In front of the whole function or class it stands in, where a type
        # the lambda's own class can name is declared.
        item = F._statement_start(code, around[0] if around else found.start(2))
        held = f"{kind} {found.group(6)}"
        if any(
            re.search(
                rf"\b(?:struct|class|enum|union|using|typename)\s+{re.escape(word)}\b"
                rf"|\btypedef\b[^;]*\b{re.escape(word)}\s*;",
                code[item:before],
            )
            for word in set(re.findall(r"[A-Za-z_]\w*", held)) - F._TYPE_WORDS - {"const", "struct"}
        ):
            continue
        count += 1
        name = f"__py2bin_points_{count}"
        changes.append((
            item, item,
            f"\ntypedef {text[found.start(2): found.end(2)].strip()} (*{name})"
            f"{text[found.start(6): found.end(6)]};\n",
        ))
        changes.append((
            found.start(2), found.end(6),
            f"{name} {found.group(3) or ''}{found.group(4)}{found.group(5)}",
        ))
    for begins, ends, said in sorted(changes, key=lambda one: one[:2], reverse=True):
        text = text[:begins] + said + text[ends:]
    return text


def _where_it_is_seen(code: str, found: Any, around: "list[int]", F: Any) -> "tuple[int, int] | None":
    """The text that can name what is declared here, where that is a function's."""

    if code[found.start() - 1] in "(,":
        # A parameter: the body that follows the parentheses it is in.
        depth, at = 0, found.start() - 1
        while at >= 0:
            depth += (code[at] in ")]}") - (code[at] in "([{")
            if depth < 0:
                break
            at -= 1
        if at < 0 or code[at] != "(":
            return None
        shut = F._closing_paren(code, at)
        opens = re.compile(r"[^;{}]*\{").match(code, shut + 1) if shut > 0 else None
        if opens is None:
            return None
        opening = opens.end() - 1
    else:
        if not around or F._OPENS_DECLARATIONS.match(code[F._statement_start(code, around[-1]): around[-1]]):
            return None
        opening = around[-1]
    try:
        return found.end(), F._matching(code, opening)
    except ValueError:
        return None
