"""Structs built from braces, given the constructor those braces call for.

    struct Log { ostream &out; int depth = 1; };      Log log{cout};
    struct Line { Point a; Point b{5}; };             Line l{{3}, {4, 6}};

A member that is a reference has to be begun, which C has no way to write, and
a default beside braces means some members are given and others are not. Both
are what a constructor's parameters say. A value goes through a parameter into
the member, so a class that would show that copy is left alone.
"""

from __future__ import annotations

from . import patterns as re

_KIND = re.compile(
    r"\s*((?:(?:const|volatile|struct|unsigned|signed|long|short)\s+)*"
    r"(?:std\s*::\s*)?[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?(?:\s+const\b)?)(?=[\s*&])"
)
_ASKED_WHAT_IT_IS = re.compile(r"\bis_\w*(?:aggregate|trivial|pod|layout|constructible)")
_A_LITERAL = re.compile(r"[-+]?\s*\.?\d[\w.]*|true|false")
_NUMBERS = frozenset(
    "const volatile unsigned signed long short int char double float bool _Bool size_t".split()
)
_NAMED_VALUES = re.compile(r"[{,]\s*\.\s*[A-Za-z_]\w*\s*[={]")


def _pieces(F, text: str, bare: str, start: int, end: int):
    """The declarations of a class body, or None where one ends in a way that
    is not read. Each is (whether it is a function, where it is)."""

    found = []
    at = begins = start
    called = False
    while at < end:
        letter = bare[at]
        if letter in "([{":
            shut = F._closing_paren(bare, at) if letter == "(" else (
                F._matching(bare, at) - 1 if letter == "{" else bare.find("]", at)
            )
            if shut < 0:
                return None
            if letter == "(" and "=" not in bare[begins: at]:
                called = True
            at = shut + 1
            if letter == "{" and called:
                found.append((True, begins, at))
                begins, called = at, False
            continue
        if letter == ";":
            if bare[begins: at].strip():
                found.append((called, begins, at))
            begins, called = at + 1, False
        at += 1
    return None if bare[begins: end].strip() else found


def _members(F, text: str, bare: str, start: int, end: int):
    """(type, `*` and `&`, name, its default) of each, or None."""

    pieces = _pieces(F, text, bare, start, end)
    if pieces is None:
        return None
    read = []
    for called, begins, ends in pieces:
        if called:
            continue
        if re.match(r"\s*(?:using|typedef|friend|enum|static|struct\s+\w+\s*\{|union|mutable|template)\b", bare[begins: ends]):
            return None
        kind = _KIND.match(bare, begins, ends)
        if kind is None:
            return None
        for one in F._split_arguments(text[kind.end(): ends]):
            said = re.fullmatch(
                r"\s*((?:\*\s*(?:const\b\s*)?)*&?)\s*([A-Za-z_]\w*)\s*(?:=\s*(.+?)|(\{.*\}))?\s*", one, re.S
            )
            if said is None:
                return None
            value = said.group(3) or said.group(4)
            if value is not None and value.startswith("{"):
                value = f"{kind.group(1).strip()}{value}" if not said.group(1) else value[1:-1].strip() or "0"
            read.append((text[kind.start(1): kind.end(1)].strip(), said.group(1), said.group(2), value))
    return read


def _structs(F, text: str):
    """Each struct with nothing in it but members and methods."""

    shipped = F._classes_shipped()
    bare = F._without_literals(text)
    bodies: "dict[str, str]" = {}
    plain: "dict[str, tuple]" = {}
    for head in F._CLASS_HEAD.finditer(bare):
        name = head.group(2)
        if name in shipped or name.startswith("__"):
            continue
        ends = F._matching(bare, head.end() - 1) - 1
        inside = bare[head.end(): ends]
        if name in bodies:
            bodies[name] += inside
            plain.pop(name, None)
            continue
        bodies[name] = inside
        if (
            not head.group(0).lstrip().startswith("struct")
            or ":" in head.group(0).replace("::", "")
            or re.search(r"\btemplate\s*<[^{};]*>\s*$", bare[: head.start()][-300:])
            or re.search(rf"(?<![\w~]){name}\s*\(", re.sub(r"~\s+", "~", inside))
            or re.search(r"\b(?:private|protected|public|virtual)\b", inside)
        ):
            continue
        members = _members(F, text, bare, head.end(), ends)
        # A default may be worked out from the members before it, which a
        # parameter's cannot: `int id = next(); string name = label(id);`.
        inner = {called for _kind, _how, called, _value in members or ()} | {"this"}
        inner |= set(re.findall(r"([A-Za-z_]\w*)\s*\(", F._at_its_own_level(inside)))
        inner |= set(re.findall(r"\bstatic\b[^;(){}]*?([A-Za-z_]\w*)\s*(?:=[^;]*)?;", inside))
        if members and not any(
            inner & set(re.findall(r"(?<![\w.>:])[A-Za-z_]\w*", F._without_literals(value)))
            for _kind, _how, _called, value in members if value
        ):
            plain[name] = (head.end(), members)
    return bodies, plain


def _shows_a_copy(name: str, bodies: "dict[str, str]", asked: "set[str]") -> bool:
    if name in asked or name not in bodies:
        return False
    asked.add(name)
    inside = bodies[name]
    if re.search(rf"~\s*{name}\b|(?<!\w){name}\s*\(\s*(?:const\s+)?{name}\s*(?:const\s*)?&", inside):
        return True
    return any(_shows_a_copy(word, bodies, asked) for word in set(re.findall(r"[A-Za-z_]\w*", inside)))


def _passed_on(kind: str, how: str, bodies) -> bool:
    if how:
        return True
    words = re.findall(r"[A-Za-z_]\w*", kind)
    # An owner is not copied at all.
    return not any(word in ("unique_ptr", "thread", "unique_lock", "atomic", "mutex") for word in words) and not any(
        _shows_a_copy(word, bodies, set()) for word in words
    )


def _built(F, text: str, chosen: "dict[str, tuple]", explicit: bool) -> str:
    for name, (at, members) in sorted(chosen.items(), key=lambda each: -each[1][0]):
        taken, begun, may = [], [], True
        for index, (kind, how, called, value) in reversed(list(enumerate(members))):
            may = may and "&" not in how
            default = value or (f"{kind}()" if not how else "0")
            taken.insert(0, f"{kind} {how}__a{index}" + (f" = {default}" if may else ""))
            begun.insert(0, f"{called}(__a{index})")
        said = "explicit " if explicit else ""
        text = f"{text[:at]} {said}{name}({', '.join(taken)}) : {', '.join(begun)} {{}}{text[at:]}"
    return text


def with_references(text: str, F) -> str:
    """The ones with a member that is a reference."""

    if "&" not in text or _ASKED_WHAT_IT_IS.search(text):
        return text
    bodies, plain = _structs(F, text)
    chosen = {
        name: each for name, each in plain.items()
        if any("&" in how for _kind, how, _name, _value in each[1])
        and all(_passed_on(kind, how, bodies) for kind, how, _name, _value in each[1])
    }
    return _built(F, text, chosen, False) if chosen else text


def with_defaults(text: str, F) -> str:
    """And the ones with a default, or one of these inside, and the braces
    inside their braces said to be what they are."""

    bare = F._without_literals(text)
    if "{" not in bare or _ASKED_WHAT_IT_IS.search(bare) or _NAMED_VALUES.search(bare):
        return text
    bodies, plain = _structs(F, text)
    chosen = {
        name: each for name, each in plain.items()
        if any(value or "&" in how for _kind, how, _name, value in each[1])
    }
    while True:
        more = {
            name: each for name, each in plain.items() if name not in chosen
            and any(not how and kind.split()[-1] in chosen for kind, how, _name, _value in each[1])
        }
        if not more:
            break
        chosen.update(more)
    chosen = {
        name: each for name, each in chosen.items()
        if all(_passed_on(kind, how, bodies) for kind, how, _name, _value in each[1])
    }
    if not chosen:
        return text
    kinds = {name: each[1] for name, each in plain.items()}
    #: The ones values are given to, which are all that need one.
    given: "set[str]" = set()

    def said(name: str, inside: str, at: int) -> str:
        """`Line{{3}, {4, 6}}`, with what each of them is."""

        values = [one for one in F._split_arguments(inside) if one.strip()]
        if values:
            given.add(name)
        if len(values) == 1 and name in (F._deduced_type(values[0].strip(), text, at) or "").split():
            return inside
        def taken(name: str, left: "list[str]") -> "list[str]":
            """The values for the members of `name`, off the front of `left`."""

            written = []
            for kind, how, _called, _default in kinds[name]:
                if not left:
                    break
                value = left[0].strip()
                held = kind.split()[-1]
                if value.startswith("{") and not how:
                    inner = value[1:-1]
                    inner = said(held, inner, at) if held in kinds else inner
                    value = f"{kind}{{{inner}}}" if inner.strip() else f"{kind}()"
                elif value.startswith("{"):
                    value = value[1:-1].strip() or "0"
                elif held in kinds and not how:
                    named = re.match(r"([A-Za-z_]\w*)\s*\{", value)
                    if named is not None and named.group(1) == held and value.endswith("}"):
                        value = f"{held}{{{said(held, value[named.end(): -1], at)}}}"
                    else:
                        given_as = "int" if _A_LITERAL.fullmatch(value) else F._deduced_type(value, text, at) or ""
                        words = re.findall(r"\w+", given_as)
                        if held not in words:
                            if not words or not all(word in _NUMBERS for word in words) or "*" in given_as:
                                raise _apart(F, text, at, name)
                            # A number is no such member, so its braces were
                            # left out, and it takes what its own members do.
                            if held in chosen:
                                given.add(held)
                            written.append(f"{held}{{{', '.join(taken(held, left))}}}")
                            continue
                written.append(value)
                del left[0]
            return written

        left = list(values)
        written = taken(name, left)
        if left:
            raise _apart(F, text, at, name)
        return ", ".join(written)

    words = "|".join(sorted(chosen, key=len, reverse=True))
    use = re.compile(
        rf"(?<![\w.>~])({words})\b(\s+[A-Za-z_]\w*)?(\s*\[[^\[\]]*\])?(\s*=)?\s*(\{{)"
    )
    edits = []
    done = -1
    for one in use.finditer(bare):
        if one.start() < done or re.search(
            # A class of the name, one built on it, and a function answering it.
            r"\b(?:struct|class)\b[^;{}()=]*$|->\s*(?:const\s+)?$", bare[max(0, one.start() - 400): one.start()]
        ):
            continue
        name = one.group(1)
        shut = F._matching(bare, one.start(5)) - 1
        inside = text[one.end(): shut]
        if one.group(3):
            rows = [each.strip() for each in F._split_arguments(inside) if each.strip()]
            if not all(row.startswith("{") or re.match(rf"{name}\s*[{{(]", row) for row in rows):
                raise _apart(F, text, one.start(), name)
            fresh = ", ".join(
                f"{name}{{{said(name, row[1:-1], one.start())}}}" if row.startswith("{") else row for row in rows
            )
            edits.append((one.end(), shut, fresh))
        else:
            fresh = said(name, inside, one.start())
            if one.group(4) and one.group(2):
                edits.append((one.start(4), one.start(5), ""))
            edits.append((one.end(), shut, fresh))
        done = shut
    for back in re.finditer(r"\breturn\s*(\{)", bare):
        holds = _answers(F, bare, back.start())
        if holds in chosen:
            shut = F._matching(bare, back.start(1)) - 1
            edits.append((back.start(1), shut, f"{holds}{{{said(holds, text[back.end(): shut], back.start())}"))
    if not given & set(chosen):
        return text
    for start, end, fresh in sorted(edits, reverse=True):
        text = text[:start] + fresh + text[end:]
    _bodies, plain = _structs(F, text)
    return _built(F, text, {name: plain[name] for name in chosen if name in plain and name in given}, True)


def _answers(F, bare: str, at: int) -> str:
    """The class the function around `at` says it answers."""

    best = ""
    for one in re.finditer(r"(?<![\w.>])([A-Za-z_]\w*)\s+(?:(?:\w+\s*::\s*)*operator\s*(?:\(\s*\)|\[\s*\]|[^\w\s(]+)|[A-Za-z_][\w:]*)\s*(\()", bare[: at]):
        shut = F._closing_paren(bare, one.start(2))
        body = re.compile(r"\s*(?:const\s*)?(?:noexcept\s*)?\{").match(bare, shut + 1) if shut > 0 else None
        if body is not None and body.end() <= at < F._matching(bare, body.end() - 1):
            best = one.group(1) if one.group(1) not in ("else", "return", "new") else best
    return best


def _apart(F, text: str, at: int, name: str):
    return F.CppTranslationError(
        "<c++>", F._line_of(text, at),
        f"the values given to {name} do not say which member each is for; put "
        f"the braces of each member around its own",
    )


_SAID_TWICE = re.compile(r"(?<![\w.>])([A-Za-z_][\w:]*)(\s+[A-Za-z_]\w*)(\s*=\s*)(\1\s*)(\{)")


def members_said_once(text: str, F) -> str:
    """`Box b = Box{5};` beside a member: the braces build the member itself."""

    bare = F._without_literals(text)
    edits = []
    for one in _SAID_TWICE.finditer(bare):
        ends = F._matching(bare, one.start(5))
        if re.search(r"[(,]\s*(?:const\s+)?$", bare[: one.start()]) and re.compile(r"\s*[,)]").match(bare, ends):
            # A parameter's own value: `Box b = Box(5)`, where that is a
            # constructor and not a list.
            kind = one.group(1)
            if text[one.end(): ends - 1].strip() and not re.search(
                rf"(?<![\w~]){re.escape(kind)}\s*\(\s*(?:const\s+)?(?:std\s*::\s*)?initializer_list\b", bare
            ) and re.search(
                rf"(?<![\w~]){re.escape(kind)}\s*\([^()]*\)\s*(?:noexcept\s*)?[:{{;]", bare
            ):
                edits.append((ends - 1, ends, ")"))
                edits.append((one.start(5), one.end(5), "("))
            continue
        opened = F._enclosing_brace(bare, one.start())
        if opened < 0 or not re.search(
            r"(?<!\w)(?:struct|class|union)\b[^;{}()=]*$", bare[max(0, opened - 300): opened]
        ):
            continue
        if re.compile(r"\s*;").match(bare, ends) and text[one.end(): ends - 1].strip():
            edits.append((one.start(3), one.start(5), ""))
    for start, end, fresh in sorted(edits, reverse=True):
        text = text[:start] + fresh + text[end:]
    return text
