"""What a reference is bound to, worked out where the call stands.

    while (less(i + 1, n))        bool less(const long &, const long &);

A reference is handed an address, and `i + 1` has none, so its value is given
a name in front of the statement and the name's address is handed over:

    long bound = i + 1;
    while (less(&bound, &n))

That is what C++ does in a statement that runs once from its start to its end.
In front of a loop it was worked out one time for every turn, and to the right
of `&&`, `||` or `?` whether or not that side was reached. There the name is
declared in front and given its value in the call:

    long bound;
    while (less((bound = i + 1, &bound), &n))
"""

from __future__ import annotations

from typing import Any

from . import patterns as re

_NAMED = r"__py2bin_(?:bound|value)_[A-Za-z]?\d+"
_BOUND = re.compile(
    rf"(?<![\w.>*])((?:const\s+)?(?:struct\s+)?[A-Za-z_][\w ]*?(?:\s*\*\s*(?:const\b)?)*)\s*\b({_NAMED})\s*=\s*"
)
_LATER = re.compile(r"&&|\|\||\?")


def placed(text: str, F: Any) -> str:
    """The text with each such value worked out where it is handed over."""

    if "__py2bin_bound_" not in text and "__py2bin_value_" not in text:
        return text
    code = F._without_literals(text)
    # From the last to the first: one may be handed to a call in the next.
    # What is written ahead of one gives no other a value, so they keep count.
    every = list(_BOUND.finditer(code))
    for index in range(len(every) - 1, -1, -1):
        found = every[index]
        kind, name = found.group(1), found.group(2)
        if kind.split()[0] in ("return", "else", "goto", "case"):
            continue
        ends = _statement_ends(code, found.end())
        if ends < 0:
            continue
        # The statement it stands in front of, past others of its kind.
        begins = ends + 1
        while True:
            another = re.compile(r"\s*(?:[A-Za-z_][\w ]*?[\s*]+)(?:" + _NAMED + r")\s*(;|=)").match(code, begins)
            if another is None:
                break
            begins = (
                another.end() if another.group(1) == ";" else _statement_ends(code, another.end()) + 1
            )
        head = re.compile(r"\s*(else\b\s*(?:if\b)?|while\b|for\b|do\b)?").match(code, begins)
        shut = _head_ends(code, begins)
        used = [one.start() for one in re.finditer(rf"\b{name}\b", code[ends:shut])]
        inside = _in_a_loops_head(code, found.start())
        ahead = code[: found.start()].rstrip()
        astray = inside >= 0 or ahead[-1:] not in (";", "{", "}", ")", "")
        if not used or not (
            astray or head.group(1) or _LATER.search(code[begins: ends + used[0]])
        ):
            continue
        if len(used) != 1:
            raise F.CppTranslationError(
                "<c++>", 0,
                "a value handed over by reference is worked out in a condition here, and is "
                "used in it more than once; assign it to a variable on a line before this one",
            )
        at = ends + used[0]
        value = text[found.end(): ends].strip()
        addressed = re.before(r"&\s*$", code, at)
        before = addressed.start() if addressed is not None else at
        said = f"({name} = {value}, {'&' if addressed is not None else ''}{name})"
        declared = f" {re.sub(r'^const ', '', kind).strip() if '*' not in kind else kind} {name};"
        opens = _block_opens(code, found.start() if inside < 0 else inside)
        text = (
            text[:opens] + declared + text[opens: found.start()] + text[ends + 1: before]
            + said + text[at + len(name):]
        )
        code = F._without_literals(text)
        every = list(_BOUND.finditer(code))
    return text


def _statement_ends(code: str, at: int) -> int:
    depth = 0
    for index in range(at, len(code)):
        one = code[index]
        depth += (one in "([{") - (one in ")]}")
        if one == ";" and depth == 0:
            return index
        if depth < 0:
            return -1
    return -1


def _head_ends(code: str, at: int) -> int:
    """Past the statement at `at`, or past its head where it has a block."""

    depth = 0
    for index in range(at, len(code)):
        one = code[index]
        depth += (one in "([") - (one in ")]")
        if one in ";{" and depth <= 0 or one == "}":
            return index
    return len(code)


def _in_a_loops_head(code: str, at: int) -> int:
    """Where the `for (` whose parentheses hold `at` begins, or -1."""

    depth = 0
    for index in range(at - 1, -1, -1):
        one = code[index]
        if one in "{}":
            return -1
        depth += (one == ")") - (one == "(")
        if depth < 0:
            begins = re.before(r"\bfor\s*$", code, index)
            return begins.start() if begins is not None else -1
    return -1


def _block_opens(code: str, at: int) -> int:
    """Just inside the innermost block that `at` stands in."""

    depth = 0
    for index in range(at - 1, -1, -1):
        depth += (code[index] == "}") - (code[index] == "{")
        if depth < 0:
            return index + 1
    return 0
