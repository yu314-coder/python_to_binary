"""What a program reads out of a `std::variant`, and a `std::tuple` by type.

A variant here is a class with a tag and room for each of its alternatives,
and which of them `get<string>(v)` means is a question about the type of `v`:
its list of alternatives. So each of these is written as the member it names
while the types are still spelled in the text:

    get<string>(v)               v.__get_2()
    get_if<int>(&v)              v.__if_0()
    holds_alternative<int>(v)    (v.__tag == 0)

`visit(f, v)` is the statement it stands in, written once for each
alternative, with the call of `f` on that one:

    cout << visit(f, v);         if (v.__tag == 0) { int &a = v.__unbuilt_0; cout << f(a); }
                                 else { string &a = v.__unbuilt_1; cout << f(a); }

which is what lets `f` be a generic lambda, a class with a form for each, or
several lambdas inherited into one: in every arm the type of what it is
handed is written down.
"""

from __future__ import annotations

import re

_BY_KIND = re.compile(
    r"(?<![.\w>])(?:std\s*::\s*)?(get|get_if|holds_alternative)\s*(?=<)"
)
_VISIT = re.compile(r"(?<![.\w>])(?:std\s*::\s*)?visit\s*\(")
_SPELLED = re.compile(r"(?<![.\w>])(variant|tuple)\s*(?=<)")
_NOT_REPEATED = re.compile(r"^\s*(?:if|while|for|switch|else|do|case|default|goto)\b")
_DECLARED = re.compile(
    r"^\s*((?:const\s+)?(?:auto|[A-Za-z_][\w:]*(?:\s+[A-Za-z_]\w*)*?)"
    r"(?:\s*<[^;=(){}]*>)?[\s*]*?)\s*\b([A-Za-z_]\w*)\s*=\s*$"
)


def _bare(spelled: str) -> str:
    """A type with what says nothing about which one it is taken off."""

    spelled = re.sub(r"\b(?:const|volatile|struct|class|typename)\b|&", " ", spelled)
    spelled = re.sub(r"\bstd\s*::\s*", "", spelled)
    return re.sub(r"\s+", " ", re.sub(r"\s*([*<>,])\s*", r"\1", spelled)).strip()


class _Kinds:
    """Every variant and tuple a unit names, and what each may hold."""

    def __init__(self, text: str, frontend) -> None:
        self.text = text
        self.F = frontend
        self.bare = frontend._without_literals(text)
        #: The name its copy gets, and each alias -> (which, [what it holds]).
        self.held: "dict[str, tuple[str, list[str]]]" = {}
        for found in _SPELLED.finditer(self.bare):
            shut = frontend._closing_angle(self.bare, found.end())
            if shut < 0:
                continue
            given = [
                one.strip()
                for one in frontend._split_template_arguments(text[found.end() + 1: shut])
                if one.strip()
            ]
            if not given:
                continue
            what = (found.group(1), given)
            self.held[frontend._instantiated_name(found.group(1), given)] = what
            self.held[_bare(text[found.start(): shut + 1])] = what
            ahead = self.bare[max(0, found.start() - 200): found.start()]
            alias = re.search(r"\busing\s+([A-Za-z_]\w*)\s*=\s*(?:std\s*::\s*)?$", ahead)
            if alias is not None:
                self.held[alias.group(1)] = what
            alias = re.match(r"\s*([A-Za-z_]\w*)\s*;", self.bare[shut + 1:])
            if alias is not None and re.search(r"\btypedef\s+(?:std\s*::\s*)?$", ahead):
                self.held[alias.group(1)] = what

    def element(self, name: str, at: int) -> "tuple[str, list[str]] | None":
        """The one variant what `name` is declared as holds: `vector<Shape> v`."""

        last = None
        for last in re.finditer(
            rf"(?<![.\w>])([A-Za-z_]\w*)\s*(<[^;(){{}}]*>)\s*[&*]?\s*{re.escape(name)}\b",
            self.bare[:at],
        ):
            pass
        if last is None or last.group(1) in ("variant", "tuple"):
            return None
        given = self.text[last.start(2) + 1: last.end(2) - 1]
        found = [
            self.held[_bare(one)]
            for one in self.F._split_template_arguments(given)
            if _bare(one) in self.held
        ]
        return found[0] if len(found) == 1 else None

    def of(self, expression: str, at: int) -> "tuple[str, list[str]] | None":
        spelled = expression.strip()
        while (
            spelled.startswith("(")
            and self.F._closing_paren(spelled, 0) == len(spelled) - 1
        ):
            spelled = spelled[1:-1].strip()
        if spelled.isidentifier():
            # Nearest above, by the type as it is spelled there.
            last = None
            for last in re.finditer(
                rf"(?<![.\w>])(variant|tuple)\s*<[^;(){{}}]*>\s*[&*]?\s*{re.escape(spelled)}\b",
                self.bare[:at],
            ):
                pass
            read = self.F._deduced_type(spelled, self.text, at)
            found = self.held.get(_bare(str(read or "")).rstrip("*").strip())
            if found is not None:
                return found
            if last is not None and (
                read is None or self.F._still_in_scope(self.bare, last.start(), at)
            ):
                shut = self.F._closing_angle(self.bare, last.end(1) + len(
                    re.match(r"\s*", self.bare[last.end(1):]).group()
                ))
                return self.held.get(_bare(self.text[last.start(): shut + 1]))
            # `auto &x = all[0];`: what that is.
            given = None
            for given in re.finditer(
                rf"\bauto\b[\s&*]*\b{re.escape(spelled)}\s*=(?!=)\s*([^;{{}}]*);",
                self.bare[:at],
            ):
                pass
            if given is not None:
                return self.of(self.text[given.start(1): given.end(1)], given.start())
            # `for (const auto &s : shapes)`: an element of what is walked.
            walked = None
            for walked in re.finditer(
                rf"\bfor\s*\([^;(){{}}]*?\bauto\b[\s&*]*{re.escape(spelled)}\s*:(?!:)\s*([A-Za-z_]\w*)\s*\)",
                self.bare[:at],
            ):
                pass
            return self.element(walked.group(1), walked.start()) if walked is not None else None
        read = self.F._deduced_type(spelled, self.text, at)
        found = self.held.get(_bare(str(read or "")).rstrip("*").strip())
        if found is None:
            reached = re.fullmatch(
                r"([A-Za-z_]\w*)\s*(?:\[.*\]|\.\s*(?:at|front|back)\s*\([^()]*\))|\*\s*([A-Za-z_]\w*)",
                spelled, re.S,
            )
            if reached is not None:
                found = self.element(reached.group(1) or reached.group(2), at)
        return found


def read_by_kind(text: str, frontend) -> str:
    """`get`, `get_if` and `holds_alternative` as the member each means."""

    F = frontend
    if not re.search(r"(?<![.\w>])(?:class|struct)\s+(?:tuple|variant)\b", text):
        return text
    text = _held_afresh(_how_many(text, F), F)
    # The last first, so an inner one is written before what holds it is read.
    at = len(text) + 1
    kinds = None
    while True:
        bare = F._without_literals(text)
        found = None
        for one in _BY_KIND.finditer(bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        shut = F._closing_angle(bare, found.end())
        if shut < 0:
            continue
        opening = re.compile(r"\s*\(").match(bare, shut + 1)
        if opening is None:
            continue
        closing = F._closing_paren(bare, opening.end() - 1)
        if closing < 0:
            continue
        inside = text[opening.end(): closing].strip()
        kinds = _Kinds(text, F) if kinds is None or kinds.text != text else kinds
        what = found.group(1)
        reached = inside
        if what == "get_if" and inside.startswith("&"):
            reached = inside[1:].strip()
        holder = kinds.of(reached, found.start())
        if holder is None:
            continue
        which, alternatives = holder
        wanted = text[found.end() + 1: shut].strip()
        if wanted.isdigit():
            where = int(wanted)
            if where >= len(alternatives):
                continue
        else:
            plain = [_bare(one) for one in alternatives]
            if plain.count(_bare(wanted)) != 1:
                continue
            where = plain.index(_bare(wanted))
        if which == "tuple":
            if what != "get":
                continue
            written = f"({inside}).__{where}"
        elif what == "holds_alternative":
            held = inside if F._steps_only(inside) else f"({inside})"
            written = f"({held}.__tag == {where})"
        elif what == "get":
            # Bare where it is a name and steps from it, as any call is.
            held = inside if F._steps_only(inside) else f"({inside})"
            written = f"{held}.__get_{where}()"
        elif inside.startswith("&"):
            held = reached if F._steps_only(reached) else f"({reached})"
            written = f"{held}.__if_{where}()"
        else:
            written = f"({inside})->__if_{where}()"
        text = text[:found.start()] + written + text[closing + 1:]


_HOW_MANY = re.compile(
    r"(?<![.\w>])(?:std\s*::\s*)?(?:variant_size|tuple_size)(_v)?\s*(<)"
)


def _how_many(text: str, F) -> str:
    """`variant_size_v<V>` as the number it is."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _HOW_MANY.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_angle(bare, found.start(2))
        ends = re.compile(r"\s*::\s*value\b|\s*\{\s*\}").match(bare, shut + 1) if shut > 0 else None
        if shut < 0 or (found.group(1) is None and ends is None):
            continue
        held = _Kinds(text, F).held.get(_bare(text[found.end(): shut]))
        if held is None:
            continue
        ends_at = shut + 1 if found.group(1) else ends.end()
        text = f"{text[: found.start()]}((unsigned long){len(held[1])}){text[ends_at:]}"
        at = found.start()


def _held_afresh(text: str, F) -> str:
    """`v.emplace<string>("hey")` as the member that puts one there."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(
            r"(?<![\w.>])([A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*)\s*(\.|->)\s*emplace\s*(<)"
        ).search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_angle(bare, found.start(3))
        opens = re.compile(r"\s*\(").match(bare, shut + 1) if shut > 0 else None
        if opens is None:
            continue
        holder = _Kinds(text, F).of(found.group(1), found.start())
        if holder is None or holder[0] != "variant":
            continue
        wanted = _bare(text[found.end(): shut])
        plain = [_bare(one) for one in holder[1]]
        if wanted.isdigit() and int(wanted) < len(plain):
            where = int(wanted)
        elif plain.count(wanted) == 1:
            where = plain.index(wanted)
        else:
            continue
        closing = F._closing_paren(bare, opens.end() - 1)
        inside = text[opens.end(): closing].strip()
        kind = holder[1][where]
        if not inside:
            value = f"{kind}()"
        elif "*" in kind or all(word in F._TYPE_WORDS for word in plain[where].split()):
            value = f"({kind})({inside})"
        else:
            value = f"{kind}({inside})"
        text = (
            f"{text[: found.end(2)]}__put_{where}({value}){text[closing + 1:]}"
        )


def _lambda_takes(spelled: str, frontend) -> "str | None":
    """The type of a lambda's one parameter, `auto` where it is that."""

    opened = frontend._without_literals(spelled)
    capture = opened.find("]")
    if not opened.lstrip().startswith("[") or capture < 0:
        return None
    paren = re.compile(r"\s*\(").match(opened, capture + 1)
    if paren is None:
        return None
    shut = frontend._closing_paren(opened, paren.end() - 1)
    given = [
        one for one in frontend._split_arguments(spelled[paren.end(): shut]) if one.strip()
    ]
    if len(given) != 1:
        return None
    one = given[0].strip()
    if re.search(r"\bauto\b", one):
        return "auto"
    named = re.search(r"[\s*&>]([A-Za-z_]\w*)$", one)
    held = _bare(one)
    if named is not None:
        kept = _bare(one[: named.start(1)])
        if kept and kept not in ("unsigned", "signed", "long", "short"):
            held = kept
        elif named.group(1) not in ("int", "long", "short", "char", "double"):
            held = kept
    return held


def _inherits_its_arguments(text: str, name: str) -> "re.Match[str] | None":
    """`template<class... Ts> struct name : Ts... { ... };`, where there is one."""

    return re.search(
        rf"\btemplate\s*<\s*(?:class|typename)\s*\.\.\.\s*([A-Za-z_]\w*)\s*>\s*"
        rf"(?:struct|class)\s+{re.escape(name)}\s*(?:final\s*)?:\s*(?:public\s+)?\1\s*\.\.\.\s*\{{"
        rf"\s*(?:public\s*:\s*)?using\s+\1\s*::\s*operator\s*\(\s*\)\s*\.\.\.\s*;\s*\}}\s*;",
        text,
    )


def write_visits(text: str, frontend) -> str:
    """Each statement with a `visit` in it, once for each alternative."""

    F = frontend
    if not re.search(r"(?<![.\w>])(?:class|struct)\s+variant\b", text):
        return text
    counter = 0
    passed = 0
    gathered: "set[str]" = set()
    while True:
        bare = F._without_literals(text)
        found = _VISIT.search(bare, passed)
        if found is None:
            break
        passed = found.end()
        closing = F._closing_paren(bare, found.end() - 1)
        if closing < 0:
            continue
        given = [
            one.strip()
            for one in F._split_arguments(text[found.end(): closing]) if one.strip()
        ]
        if len(given) > 2:
            written = _several_visited(text, bare, found.start(), closing, given, counter, F)
            if written is not None:
                text, passed = written
                counter += 1
            continue
        if len(given) != 2:
            continue
        visitor, visited = given
        begins = F._statement_holding(bare, found.start())
        ends = F._statement_end(text, closing + 1)
        if begins is None or ends < 0 or text[ends] != ";":
            continue
        holder = _Kinds(text, F).of(visited, found.start())
        if holder is None or holder[0] != "variant":
            continue
        alternatives = holder[1]
        lead = text[begins: found.start()]
        rest = text[closing + 1: ends]
        if _NOT_REPEATED.match(lead):
            continue
        root = re.match(r"[A-Za-z_]\w*", visited)
        if root is not None and re.search(
            # But for being asked which it holds, which changes nothing.
            rf"(?<![\w.]){re.escape(root.group())}\b"
            rf"(?!\s*\.\s*(?:index\s*\(\s*\)|__tag\b(?!\s*=(?!=))))",
            re.sub(
                rf"\bholds_alternative\s*<[^;()]*?>\s*\(\s*{re.escape(root.group())}\s*\)",
                " ", F._without_literals(lead + rest),
            ),
        ):
            continue  # it may change while the statement runs
        counter += 1
        made = ""
        seen = visited
        if not visited.isidentifier():
            seen = f"__py2bin_visited_{counter}"
            constant = "const " if visited.endswith(")") else ""
            made += f"{constant}variant<{', '.join(alternatives)}> &{seen} = {visited}; "
        else:
            constant = ""
        # What is called for each alternative.
        listed = re.match(r"([A-Za-z_]\w*)\s*(?:<[^{}()]*>)?\s*([({])", visitor)
        called: "list[str] | None"
        if listed is not None and _inherits_its_arguments(text, listed.group(1)):
            each = [
                one.strip()
                for one in F._split_arguments(visitor[listed.end(): -1]) if one.strip()
            ]
            takes = [_lambda_takes(one, F) for one in each]
            called = []
            for one in alternatives:
                held = _bare(one)
                where = (
                    takes.index(held) if held in takes
                    else takes.index("auto") if "auto" in takes
                    else -1
                )
                if where < 0:
                    called = None
                    break
                called.append(f"__py2bin_visitor_{counter}_{where}")
            if called is None:
                continue
            gathered.add(listed.group(1))
            made += "".join(
                f"auto __py2bin_visitor_{counter}_{where} = {one}; "
                for where, one in enumerate(each)
                if f"__py2bin_visitor_{counter}_{where}" in called
            )
        elif visitor.isidentifier():
            called = [visitor] * len(alternatives)
        elif visitor.startswith("["):
            made += f"auto __py2bin_visitor_{counter} = {visitor}; "
            called = [f"__py2bin_visitor_{counter}"] * len(alternatives)
        elif listed is not None and re.search(r"[({]\s*[)}]$", visitor):
            made += f"{visitor[: listed.end(1)]} __py2bin_visitor_{counter}; "
            called = [f"__py2bin_visitor_{counter}"] * len(alternatives)
        else:
            continue
        declared = _DECLARED.match(lead) if not rest.strip() else None
        if declared is not None and declared.group(1).split()[0] in ("return", "throw", "delete"):
            declared = None
        if declared is None and re.match(
            r"\s*(?:const\s+|static\s+)*(?:auto|[A-Za-z_][\w:]*(?:\s*<[^;=]*>)?)\s*[&*]*\s+[&*]*[A-Za-z_]\w*\s*(?:=(?!=)|[({])",
            F._without_literals(lead),
        ) and not re.match(r"\s*(?:return|throw|delete)\b", lead):
            continue  # what it declares would be gone with the arm
        ahead = ""
        if declared is not None:
            kind, name = declared.group(1).strip(), declared.group(2)
            if re.search(r"\bauto\b", kind):
                answered = _what_it_answers(visitor, listed, text, F) or _what_it_returns(
                    visitor, listed, alternatives, text, found.start(), F
                )
                if answered is None:
                    continue
                kind = answered
            plain = _bare(kind)
            if "*" in plain or all(word in F._TYPE_WORDS for word in plain.split()):
                ahead = f"{plain} {name}; "
                lead = f"{name} = "
            else:
                ahead = f"{plain} {name}; {F._FILLED_MARK}({name}); "
                lead = f"{plain} {F._INTO_PREFIX}{name} = "
        arms = []
        for where, one in enumerate(alternatives):
            alternative = f"__py2bin_alternative_{counter}"
            opens = (
                f"if ({seen}.__tag == {where}) " if where < len(alternatives) - 1 else ""
            )
            arms.append(
                f"{opens}{{ {constant}{one} &{alternative} = {seen}.{F._UNBUILT}{where}; "
                f"{lead}{called[where]}({alternative}){rest}; }}"
            )
        written = f"{ahead}{{ {made}{' else '.join(arms)} }}"
        # On as many lines as it was.
        written += "\n" * (
            text.count("\n", begins, ends + 1) - written.count("\n")
        )
        text = text[:begins] + " " + written + text[ends + 1:]
        passed = begins
    for name in gathered:
        # The class that gathers them, and the guide that says how, once
        # nothing builds one any more.
        head = _inherits_its_arguments(text, name)
        without = text[: head.start()] + "\n" * head.group().count("\n") + text[head.end():]
        without = re.sub(
            rf"\btemplate\s*<\s*(?:class|typename)\s*\.\.\.\s*([A-Za-z_]\w*)\s*>\s*"
            rf"{re.escape(name)}\s*\(\s*\1\s*\.\.\.\s*\)\s*->\s*{re.escape(name)}\s*<\s*\1\s*\.\.\.\s*>\s*;",
            lambda guide: "\n" * guide.group().count("\n"),
            without,
        )
        if re.search(rf"\b{re.escape(name)}\b", F._without_literals(without)) is None:
            text = without
    return text


def _several_visited(text: str, bare: str, at: int, closing: int, given, counter: int, F):
    """`visit(f, a, b);`: an arm for each pair of what the two may hold."""

    visitor, *visited = given
    begins, ends = F._statement_holding(bare, at), F._statement_end(text, closing + 1)
    if begins is None or ends < 0 or text[ends] != ";":
        return None
    kinds = _Kinds(text, F)
    held = [kinds.of(one, at) for one in visited]
    if any(one is None or one[0] != "variant" for one in held):
        return None
    if not all(one.isidentifier() for one in visited):
        return None
    lead, rest = text[begins:at], text[closing + 1: ends]
    if _NOT_REPEATED.match(lead) or re.match(
        r"\s*(?:const\s+|static\s+)*(?:auto|[A-Za-z_][\w:]*(?:\s*<[^;=]*>)?)\s*[&*]*\s+[&*]*[A-Za-z_]\w*\s*(?:=(?!=)|[({])",
        F._without_literals(lead),
    ) and not re.match(r"\s*(?:return|throw|delete)\b", lead):
        return None
    called, made = visitor, ""
    listed = re.match(r"([A-Za-z_]\w*)\s*(?:<[^{}()]*>)?\s*[({]\s*[)}]$", visitor)
    if listed is not None or visitor.startswith("["):
        called = f"__py2bin_together_{counter}"
        made = (
            f"auto {called} = {visitor}; " if listed is None
            else f"{listed.group(1)} {called}; "
        )
    elif not visitor.isidentifier():
        return None

    def arms(depth: int, names: "list[str]") -> str:
        if depth == len(visited):
            return f"{lead}{called}({', '.join(names)}){rest}; "
        out = []
        each = held[depth][1]
        for where, kind in enumerate(each):
            name = f"__py2bin_together_{counter}_{depth}"
            opens = f"if ({visited[depth]}.__tag == {where}) " if where < len(each) - 1 else ""
            out.append(
                f"{opens}{{ {kind} &{name} = {visited[depth]}.{F._UNBUILT}{where}; "
                f"{arms(depth + 1, [*names, name])}}}"
            )
        return " else ".join(out)

    # More visits in what is left of the statement are found in each arm.
    written = f" {{ {made}{arms(0, [])} }}"
    written += "\n" * (text.count("\n", begins, ends + 1) - written.count("\n"))
    return text[:begins] + written + text[ends + 1:], begins


def compared(text: str, F) -> str:
    """`a == b` of two variants, where what they hold can be compared.

    Written into the class only for the program that asks: with a class that
    has no `==` among what it holds, there is none to write.
    """

    bare = F._without_literals(text)
    kinds = _Kinds(text, F)
    counts: "dict[int, list[str]]" = {}
    for which, given in kinds.held.values():
        if which == "variant" and not all(re.fullmatch(r"A\d", one) for one in given):
            counts.setdefault(len(given), []).extend(_bare(one) for one in given)

    def has(kind: str, sign: str) -> bool:
        if "*" in kind or kind in ("string", "string_view") or all(
            word in F._TYPE_WORDS for word in kind.split()
        ):
            return True
        head = re.search(rf"\b(?:class|struct)\s+{re.escape(kind)}\b[^;{{}}()]*\{{", bare)
        if head is None:
            return False
        inside = bare[head.end(): F._matching(bare, head.end() - 1)]
        return re.search(rf"\boperator\s*{re.escape(sign)}\s*\(", inside) is not None or re.search(
            rf"\boperator\s*{re.escape(sign)}\s*\(\s*const\s+{re.escape(kind)}\b", bare
        ) is not None

    for head in reversed(list(re.finditer(
        r"\btemplate\s*<([^<>{}]*)>\s*class\s+variant\s*\{", bare
    ))):
        many = head.group(1).count(",") + 1
        held = counts.get(many)
        if not held:
            continue
        ends = F._matching(bare, head.end() - 1) - 1
        more = ""
        for sign, name in (("==", "!="), ("<", ">=")):
            if not all(has(kind, sign) for kind in held):
                continue
            same = " ".join(
                f"if (__tag == {at}) {{ return __unbuilt_{at} {sign} __o_other.__unbuilt_{at}; }}"
                for at in range(many)
            )
            first = (
                "if (__tag != __o_other.__tag) { return " + (
                    "false" if sign == "==" else "__tag < __o_other.__tag"
                ) + "; } "
            )
            more += (
                f" bool operator{sign}(const variant &__o_other) const {{ {first}{same} return false; }}"
                f" bool operator{name}(const variant &__o_other) const {{ return !(*this {sign} __o_other); }}"
            )
            if sign == "<":
                more += (
                    " bool operator>(const variant &__o_other) const { return __o_other < *this; }"
                    " bool operator<=(const variant &__o_other) const { return !(__o_other < *this); }"
                )
        text = text[:ends] + more + text[ends:]
    return text


def listed_as_variants(text: str, F) -> str:
    """`vector<Shape>{Circle{2}, Rect{2, 3}}` with each made a `Shape`."""

    at = len(text) + 1
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.finditer(r"(?<![.\w>])(?:vector|list|deque|initializer_list)\s*(<)", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        shut = F._closing_angle(bare, found.start(1))
        if shut < 0:
            continue
        opens = re.compile(r"\s*(?:[A-Za-z_]\w*\s*)?(?:=\s*)?(\{)").match(bare, shut + 1)
        if opens is None:
            continue
        kind = text[found.end(): shut].strip()
        held = _Kinds(text, F).held.get(_bare(kind))
        if held is None or held[0] != "variant":
            continue
        ends = F._matching(bare, opens.start(1)) - 1
        given = [one.strip() for one in F._split_arguments(text[opens.end(): ends]) if one.strip()]
        if not given or any(one.startswith("{") for one in given):
            continue
        each = ", ".join(
            one if re.match(rf"{re.escape(kind)}\s*[({{]", one) else f"{kind}({one})" for one in given
        )
        text = text[: opens.end()] + each + text[ends:]


def declared_apart(text: str, F) -> str:
    """`int n = visit(f, v) + 1;` as `int n; n = visit(f, v) + 1;`."""

    bare = F._without_literals(text)
    edits = []
    for found in _VISIT.finditer(bare):
        begins = F._statement_holding(bare, found.start())
        closing = F._closing_paren(bare, found.end() - 1)
        if begins is None or closing < 0:
            continue
        declared = re.match(
            r"\s*(?:const\s+)?([a-z_][\w\s]*?)\s+([A-Za-z_]\w*)\s*(=)(?!=)",
            bare[begins: found.start()],
        )
        if declared is None or not all(
            word in F._TYPE_WORDS and word not in ("auto", "static", "const", "constexpr")
            for word in declared.group(1).split()
        ):
            continue
        ends = F._statement_end(text, closing + 1)
        alone = not bare[begins + declared.end(): found.start()].strip()
        if ends < 0 or bare[ends] != ";" or alone and not bare[closing + 1: ends].strip():
            continue
        if re.search(
            rf"(?<![\w.]){declared.group(2)}\b", bare[begins + declared.end(): ends]
        ) or "," in F._outside_brackets(bare[begins + declared.end(): ends]):
            continue
        edits.append((begins + declared.start(1), begins + declared.end(), begins,
                      f"{declared.group(1)} {declared.group(2)}; {declared.group(2)} ="))
    done = len(text) + 1
    for _start, ends, begins, written in reversed(edits):
        if ends > done:
            continue  # two in one statement: said once
        text = text[:begins] + " " + written + text[ends:]
        done = begins
    return text


def _what_it_returns(visitor, listed, alternatives, text: str, at: int, F) -> "str | None":
    """What an `auto` visitor answers, read off its one `return`.

    Asked with each alternative in the place of what it takes, and told only
    where every one of them says the same.
    """

    calls: "list[tuple[str, str, str]]" = []
    if visitor.startswith("["):
        opened = visitor.find("(", visitor.find("]"))
        shut = F._closing_paren(visitor, opened) if opened >= 0 else -1
        body = visitor.find("{", shut) if shut >= 0 else -1
        if body < 0:
            return None
        calls = [(visitor[opened + 1: shut], visitor[body + 1: visitor.rfind("}")], one)
                 for one in alternatives]
    else:
        owner = listed.group(1) if listed is not None else None
        head = F._class_body_of(text, owner) if owner else None
        if head is None:
            return None
        ends = F._matching(text, head.end() - 1)
        for one in re.finditer(r"\boperator\s*\(\s*\)\s*\(", text[head.end(): ends]):
            opened = head.end() + one.end() - 1
            shut = F._closing_paren(text, opened)
            body = text.find("{", shut)
            if shut < 0 or body < 0 or body >= ends:
                return None
            taken = text[opened + 1: shut]
            spelled = re.sub(r"[A-Za-z_]\w*\s*$", "", taken)
            within = text[body + 1: F._matching(text, body) - 1]
            each = alternatives if re.search(r"\bauto\b", spelled) else [_bare(spelled)]
            calls += [(taken, within, held) for held in each]
    answers = set()
    for taken, body, held in calls:
        name = re.search(r"([A-Za-z_]\w*|&)\s*$", taken)
        given = re.fullmatch(r"\s*return\b([^;]*);\s*", F._without_literals(body))
        if name is None or given is None or "," in F._outside_brackets(taken):
            return None
        value = body[given.start(1): given.end(1)].strip()
        placed = "" if name.group(1) == "&" else f"; {held} {name.group(1)}; "
        read = F._deduced_type(value, text[:at] + placed + text[at:], at + len(placed))
        if not read or "*" in read:
            return None
        spelled = _bare(str(read))
        answers.add("unsigned long" if spelled == "size_t" and not F._UNIT_TARGET.startswith("windows")
                    else spelled)
    return answers.pop() if len(answers) == 1 else None


def _what_it_answers(visitor: str, listed, text: str, frontend) -> "str | None":
    """What the visitor answers, where it says so: `-> T`, or its class does."""

    said = None
    if visitor.startswith("["):
        # Its own, and not that of a lambda inside it.
        opened = visitor.find("(", visitor.find("]"))
        shut = frontend._closing_paren(visitor, opened) if opened >= 0 else -1
        if shut >= 0:
            said = re.compile(
                r"\s*(?:mutable\s*)?->\s*([\w:<>,\s*]+?)\s*\{"
            ).match(visitor, shut + 1)
    if said is not None:
        return _bare(said.group(1))
    owner = None
    if listed is not None and not visitor.startswith("["):
        owner = listed.group(1)
    elif visitor.isidentifier():
        owner = _bare(str(frontend._deduced_type(visitor, text, len(text)) or ""))
    if not owner:
        return None
    for head in frontend._CLASS_HEAD.finditer(text):
        if head.group(2) != owner:
            continue
        body = text[head.end(): frontend._matching(text, head.end() - 1)]
        answers = {
            _bare(one)
            for one in re.findall(
                r"(?:^|[;{}:])\s*([\w:<>,\s*&]+?)\s*\boperator\s*\(\s*\)", body
            )
        }
        if len(answers) == 1 and "auto" not in answers:
            return answers.pop()
    return None
