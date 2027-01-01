"""Tests whose calls can throw, as statements that run when C++ runs them.

A call that can throw is given a statement of its own, in front of the one
it was in. On the right of `&&` or `||`, or in the header of a loop, that
would run it at another time; so the test itself is said in statements:

    if (a || f(b)) {        int t = !!(a); if (!t) { t = !!(f(b)); } if (t) {
    while (f(b)) {          while (1) { int t = !!(f(b)); if (!t) { break; }
    else if (a && f(b)) {}  else { if (a && f(b)) {} }
    do { ... } while (f(b)) int again = 0; while (!again || f(b)) { again = 1; ... }
"""

from __future__ import annotations

from . import patterns as re

_HEADED = re.compile(r"(\s*)(if|while|for)\s*(\()")
_A_PLACE = r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[\s*\w+\s*\])*"
_HANDED_ON = re.compile(
    rf"(\s*(?:return\b|((?:const\s+)?(?:bool|_Bool|int)\s+)?(?:{_A_PLACE}\s*=(?!=)\s*)+))(.*?)(;\s*)",
    re.S,
)
#: An assignment, which binds less tightly than any `&&`, `||` or `?:`.
_ASSIGNS = re.compile(r"(?<![=!<>])=(?!=)|(?:<<|>>)=")


def _apart_at(test: str, sign: str, F) -> "list[str]":
    """`test` cut at each `sign` outside every bracket."""

    bare = F._without_literals(test)
    depth, begins, parts = 0, 0, []
    for index, one in enumerate(bare):
        depth += (one in "([{") - (one in ")]}")
        if depth == 0 and index >= begins and bare.startswith(sign, index):
            parts.append(test[begins: index])
            begins = index + len(sign)
    return [*parts, test[begins:]]


def _choice_apart(test: str, F) -> "list[str] | None":
    """`a`, `b` and `c` of `a ? b : c`, or None."""

    bare = F._without_literals(test)
    depth, asked, mark = 0, 0, -1
    for index, one in enumerate(bare):
        depth += (one in "([{") - (one in ")]}")
        if depth:
            continue
        if one == "?":
            asked += 1
            mark = index if mark < 0 else mark
        elif one == ":" and ":" not in (bare[index - 1: index], bare[index + 1: index + 2]) and asked:
            asked -= 1
            if asked == 0:
                return [test[:mark], test[mark + 1: index], test[index + 1:]]
    return None


def _assigns(test: str, F) -> bool:
    """Whether `test` is an assignment, outside every bracket."""

    bare, depth, level = F._without_literals(test), 0, ""
    for one in bare:
        depth -= one in ")]}"
        level += one if depth == 0 else " "
        depth += one in "([{"
    return _ASSIGNS.search(level) is not None


def _unwrapped(test: str, F) -> str:
    test = test.strip()
    while test.startswith("(") and F._closing_paren(F._without_literals(test), 0) == len(test) - 1:
        test = test[1:-1].strip()
    return test


def _settled(test: str, name: str, throws, F) -> str:
    """Statements leaving in `name` whether `test` holds."""

    test = _unwrapped(test, F)
    if throws(test) and len(_apart_at(test, ",", F)) == 1 and not _assigns(test, F):
        chosen = _choice_apart(test, F)
        if chosen is not None:
            first, one, other = (_settled(each, name, throws, F) for each in chosen)
            return f"{first} if ({name}) {{ {one} }} else {{ {other} }}"
        for sign, goes_on in (("||", f"!{name}"), ("&&", name)):
            parts = _apart_at(test, sign, F)
            if len(parts) > 1:
                said = _settled(parts[0], name, throws, F)
                for one in parts[1:]:
                    said += f" if ({goes_on}) {{ {_settled(one, name, throws, F)} }}"
                return said
        inner = test[1:].strip()
        if test.startswith("!") and inner.startswith("(") and (
            F._closing_paren(F._without_literals(inner), 0) == len(inner) - 1
        ):
            return f"{_settled(inner, name, throws, F)} {name} = !{name};"
    return f"{name} = !!({test});"


#: What may stand in front of a test said first: names being read, and an
#: operator or a call that has yet to be given what follows.
_NOTHING_RUN = re.compile(r"(?:[\w\s.,(\[\]=:*<]|->|&(?!&))*")


def _asked_first(statement: str, throws, counter: "list[int]", F) -> "str | None":
    """`out << (a && f(b) ? x : y);` with the test said in front of it.

    Whether the test holds is all a choice asks of it, so its type is lost
    on nobody. Only where nothing in the statement runs before it.
    """

    bare = F._without_literals(statement)
    chosen = re.match(r"\s*switch\b", bare) is not None
    if not bare.rstrip().endswith("{" if chosen else ";") or re.match(
        r"\s*(?:if|else|do|while|for|case|default|goto)\b|\s*\w+\s*:(?!:)", bare
    ):
        return None
    lead = re.match(r"\s*(?:return\b)?", bare).end()
    begins = [lead]
    for index, one in enumerate(bare):
        if one in "([{":
            begins.append(index + 1)
        elif one in ")]}":
            if len(begins) == 1:
                return None
            begins.pop()
        elif index >= lead and (
            one == "," or one == "=" and bare[index + 1] != "=" and bare[index - 1] not in "=!<>"
        ):
            begins[-1] = index + 1
        elif one == "?":
            start = begins[-1]
            if not throws(statement[start: index]):
                # What follows it is in an arm, or after a choice was made.
                return None
            before = bare[:start]
            if _NOTHING_RUN.fullmatch(before) is None or before.count("<<") > 1:
                return None
            counter[0] += 1
            name = f"__py2bin_test_{counter[0]}"
            return (
                f" int {name}; {_settled(statement[start: index], name, throws, F)} "
                f"{statement[:start]} {name} {statement[index:]}"
            )
    return None


def _kind_of_a_choice(arms: "list[str]", declared: "str | None", F) -> "str | None":
    """What `c ? a : b` answers, where that is a number or a pointer."""

    scope = F._LIFT_SCOPE[0]
    kind = F._a_conditionals_type(arms, scope, len(scope)) or declared
    if kind is None:
        return None
    kind = " ".join(re.sub(r"\bstatic\b|&", " ", str(kind)).split())
    if "*" in kind:
        return kind
    kind = F._the_number_it_is(kind, scope)
    return kind if F._usual_arithmetic(kind, kind) is not None else None


def _value_first(statement: str, throws, counter: "list[int]", F) -> "str | None":
    """`id(1, k > 0 ? f(k) : 5);` with the value of the choice said first.

    What it is an operand or an argument of may be worked out before it or
    after it, as C++ leaves open; what it stands to the right of `&&`, `||`
    or `?` of is asked first, by the choice around it.
    """

    bare = F._without_literals(statement)
    if re.match(r"\s*(?:else|do|while|for|case|default|goto)\b|\s*\w+\s*:(?!:)", bare):
        return None
    ended = re.search(r"[;{]\s*$", bare)
    if ended is None or bare.rstrip().endswith("{") and re.match(r"\s*(?:if|switch)\s*\(", bare) is None:
        return None
    lead = re.match(r"\s*(?:return\b|throw\b)?", bare).end()
    # Every place a value stands whole: between brackets, commas, an `=`, a `<<`.
    slots: "list[tuple[int, int]]" = []
    begins = [lead]
    for index in range(lead, ended.start() + 1):
        one = bare[index]
        two = bare[index: index + 2]
        if one in "([{":
            begins.append(index + 1)
        elif one in ")]}" or index == ended.start():
            slots.append((begins[-1], index))
            if len(begins) > 1:
                begins.pop()
        elif one == "," or one == "=" and bare[index + 1] != "=" and bare[index - 1] not in "=!<>" or (
            two == "<<" and bare[index + 2: index + 3] != "="
        ):
            slots.append((begins[-1], index))
            begins[-1] = index + (2 if two == "<<" else 1)
        elif two == ">>":
            return None
    for start, end in sorted(slots):
        value = statement[start:end]
        if not throws(value) or not value.strip():
            continue
        before = bare[lead:start]
        if re.search(r"&&|\|\||\?", before) or before.count("<<") > 1:
            return None
        chosen = _choice_apart(value, F)
        if chosen is None and max(len(_apart_at(value, sign, F)) for sign in ("||", "&&")) < 2:
            continue
        name = f"__py2bin_test_{counter[0] + 1}"
        if chosen is None:
            counter[0] += 1
            return (
                f" int {name}; {_settled(value, name, throws, F)} "
                f"{statement[:start]} {name} {statement[end:]}"
            )
        said = re.match(r"\s*((?:(?:const|unsigned|signed|long|short)\s+)*[A-Za-z_]\w*[\s*]+)[A-Za-z_]\w*\s*=\s*$", statement[:start])
        kind = _kind_of_a_choice(chosen[1:], said and said.group(1), F)
        if kind is None:
            return None
        counter[0] += 1
        # Nothing it points at is written through it, and it is filled below.
        kind = re.sub(r"\*\s*const\s*$", "*", kind)
        return (
            f" {kind} {name}; if ({chosen[0].strip()}) {{ {name} = {chosen[1].strip()}; }} "
            f"else {{ {name} = {chosen[2].strip()}; }} {statement[:start]} {name} {statement[end:]}"
        )
    return None


def test_apart(statement: str, throws, counter: "list[int]", F) -> "str | None":
    """The statement with its test said in front of it, or None."""

    said = _test_apart(statement, throws, counter, F)
    return said if said is not None else _value_first(statement, throws, counter, F)


def _test_apart(statement: str, throws, counter: "list[int]", F) -> "str | None":
    bare = F._without_literals(statement)
    head = _HEADED.match(bare)
    if head is None:
        asked = _asked_first(statement, throws, counter, F)
        if asked is not None:
            return asked
        handed = _HANDED_ON.fullmatch(statement)
        if handed is None:
            return None
        value, *more = _apart_at(handed.group(3), ",", F)
        value = _unwrapped(value, F)
        if max(len(_apart_at(value, sign, F)) for sign in ("||", "&&")) < 2 or (
            len(_apart_at(value, "?", F)) > 1 or _assigns(value, F)
        ):
            return None
        rest = ""
        if more:
            # `x = a || f(b), y = 1;`, and `bool p = a || f(b), q = 1;`.
            if handed.group(1).strip() == "return":
                return None
            rest = f" {handed.group(2) or ''}{','.join(more).strip()};"
            if handed.group(2) and re.match(r" [\w\s]*?[A-Za-z_]\w*\s*=(?!=)", rest) is None:
                return None
        counter[0] += 1
        name = f"__py2bin_test_{counter[0]}"
        return (
            f" int {name}; {_settled(value, name, throws, F)} "
            f"{handed.group(1)} {name}{handed.group(4)}{rest}"
        )
    shut = F._closing_paren(bare, head.start(3))
    if shut < 0 or bare[shut + 1:].strip() != "{":
        return None
    inside = statement[head.end(): shut]
    counter[0] += 1
    name = f"__py2bin_test_{counter[0]}"
    if head.group(2) == "if":
        if not throws(inside):
            return None
        return (
            f"{head.group(1)}int {name}; {_settled(inside, name, throws, F)} "
            f"if ({name}) {statement[shut + 1:]}"
        )
    header = "while (1)"
    if head.group(2) == "for":
        parts = _apart_at(inside, ";", F)
        if len(parts) != 3 or throws(parts[0]) or throws(parts[2]):
            return None
        header, inside = f"for ({parts[0]}; ;{parts[2]})", parts[1]
    if not inside.strip():
        return None
    return (
        f"{head.group(1)}{header} {statement[shut + 1:]} "
        f"int {name}; {_settled(inside, name, throws, F)} if (!{name}) {{ break; }} "
    )


def elses_apart(body: str, throws, F) -> str:
    """`else if (f(b)) { ... }` with the `if` in braces of the `else`."""

    body = _tests_first(body, throws, F)
    at = len(body) + 1
    while True:
        bare = F._without_literals(body)
        found = None
        for one in re.finditer(r"(?<!\w)else(\s+)if\s*(\()", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return body
        at = found.start()
        shut = F._closing_paren(bare, found.start(2))
        if shut < 0 or not throws(body[found.end(): shut]):
            continue
        ends = _where_the_if_ends(bare, shut, F)
        if ends > 0:
            begins = found.end(1)
            body = f"{body[:begins]}{{ {body[begins: ends]} }}{body[ends:]}"


def _tests_first(body: str, throws, F) -> str:
    """`do { ... } while (f(b));` as a loop whose test is passed over once.

    So a `continue` in it goes to the test, as it does in C++.
    """

    at = len(body) + 1
    while True:
        bare = F._without_literals(body)
        found = None
        for one in re.finditer(r"(?<![\w.>])do\s*(\{)", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return body
        at = found.start()
        try:
            ends = F._matching(bare, found.start(1))
        except ValueError:
            continue
        asked = re.compile(r"\s*while\s*(\()").match(bare, ends)
        shut = F._closing_paren(bare, asked.start(1)) if asked is not None else -1
        ended = re.compile(r"\s*;").match(bare, shut + 1) if shut > 0 else None
        if ended is None or not throws(body[asked.end(): shut]):
            continue
        name = "__py2bin_again"
        while re.search(rf"\b{name}\b", bare):
            name += "_1"
        body = (
            f"{body[:at]}{{ int {name} = 0; while (!{name} || ({body[asked.end(): shut]})) "
            f"{{ {name} = 1; {body[found.end(): ends]} }}{body[ended.end():]}"
        )


def _where_the_if_ends(bare: str, shut: int, F) -> int:
    """Past the last arm of the `if` whose test shuts there, or -1."""

    while True:
        opens = re.compile(r"\s*\{").match(bare, shut + 1)
        if opens is None:
            return -1
        try:
            ends = F._matching(bare, opens.end() - 1)
            more = re.compile(r"\s*else\b\s*(?:if\s*(\()|(?=\{))").match(bare, ends)
            if more is None:
                return ends if re.compile(r"\s*else\b").match(bare, ends) is None else -1
            if more.group(1) is None:
                return F._matching(bare, more.end())
        except ValueError:
            return -1
        shut = F._closing_paren(bare, more.start(1))
        if shut < 0:
            return -1
