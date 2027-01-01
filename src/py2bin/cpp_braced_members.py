"""Braces in a constructor's initialiser list, and on a static member.

`C() : n{3}, v{1, 2, 3}, p{a, b}, arr{1, 2} {}` says of each member what
`T n{3};` says of a variable. What that is turns on the member's type, which
is not known where the list is first read, and in a template not known until
the copy is written out. So the braces are first carried as a call -
`n(__py2bin_in_braces(3))` - that every pass reads as one argument, and once
the copies exist each is given its meaning: the arguments of a constructor, a
value, or statements that build the member where it stands.

Built where it stands and not somewhere else and copied in: a copy is a thing
a class can see, and there are none here in C++.
"""

from __future__ import annotations

import re

#: What an entry's braces are carried as.
IN_BRACES = "__py2bin_in_braces"
#: Given to a member that what stands in front of its entry has built.
BUILT_THERE = "__py2bin_built_there"

_A_LIST_BEGINS = re.compile(
    r"\)\s*(?:noexcept\b\s*(?:\([^()]*\)\s*)?)?:(?!:)"
)
_NUMBERS = frozenset(
    "int long short char double float unsigned signed _Bool bool wchar_t "
    "char8_t char16_t char32_t size_t".split()
)


def entries(bare: str, at: int):
    """The entries of the initialiser list that begins at `at`.

    Each as (name begins, name ends, opens, closes), and where the body's
    brace is; None where what stands there is not such a list.
    """

    from . import cpp_frontend as front

    named = re.compile(
        rf"\s*((?:[A-Za-z_]\w*\s*::\s*)*[A-Za-z_]\w*{front._NAMED_WITH_ARGUMENTS})\s*(?=[({{])"
    )
    found: "list[tuple[int, int, int, int]]" = []
    while True:
        one = named.match(bare, at)
        if one is None:
            return None
        opens = one.end()
        if bare[opens] == "(":
            closes = front._closing_paren(bare, opens)
        else:
            try:
                closes = front._matching(bare, opens) - 1
            except ValueError:
                return None
        if closes < 0:
            return None
        found.append((one.start(1), one.end(1), opens, closes))
        after = re.compile(r"\s*([,{])").match(bare, closes + 1)
        if after is None:
            return None
        if after.group(1) == "{":
            return found, after.start(1)
        at = after.end()


def in_parentheses(text: str) -> str:
    """`: n{3}, v{1, 2} {` with each brace carried as a call in parentheses."""

    from . import cpp_frontend as front

    bare = front._without_literals(text)
    edits: "list[tuple[int, int, str]]" = []
    for begins in _A_LIST_BEGINS.finditer(bare):
        listed = entries(bare, begins.end())
        if listed is None:
            continue
        for _named, _ends, opens, closes in listed[0]:
            if bare[opens] != "{":
                if not text[opens + 1: closes].strip():
                    # `k()` builds from nothing, as `k{}` does: a number is
                    # a zero, and an array or a plain struct is all zeros.
                    edits.append((opens + 1, closes, f"{IN_BRACES}()"))
                continue
            edits.append((opens, opens + 1, f"({IN_BRACES}("))
            # `{1, 2,}`: a comma may end a list and not a call.
            # Read from the text: a literal is spaces in the blanked copy.
            last = closes
            while last > opens + 1 and text[last - 1].isspace():
                last -= 1
            start = last - 1 if bare[last - 1] == "," else closes
            edits.append((start, closes + 1, "))"))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def opened(value: str) -> "list[str] | None":
    """What the braces an entry was given held, or None where it had none."""

    from . import cpp_frontend as front

    value = value.strip()
    head = re.match(rf"{IN_BRACES}\s*\(", value)
    if head is None:
        return None
    closes = front._closing_paren(front._without_literals(value), head.end() - 1)
    if closes != len(value) - 1:
        return None
    return [one.strip() for one in front._split_arguments(value[head.end(): closes]) if one.strip()]


def _listed(values: "list[str]") -> str:
    """What an array is given, as C spells it: characters from a string are
    written without the braces."""

    if len(values) == 1 and re.match(r'(?:u8|[uUL])?"[^"]*"$', values[0]):
        return values[0]
    return f"{{{', '.join(values) or '0'}}}"


def takes_a_list(text: str, name: str) -> "set[str]":
    """What the lists hold that a constructor of the program's class takes."""

    from . import cpp_frontend as front

    head = front._class_body_of(text, name)
    if head is None:
        return set()
    try:
        body = text[head.end(): front._matching(text, head.end() - 1) - 1]
    except ValueError:
        return set()
    # Read here and not off the parameter lists: a constructor's own list of
    # initialisers may still stand between its parameters and its body.
    held = {
        " ".join(one.group(1).split())
        for one in re.finditer(
            rf"(?<![.\w>~:]){re.escape(name)}\s*\(\s*(?:const\s+)?(?:std\s*::\s*)?initializer_list\s*"
            r"<((?:[^<>;{}()]|<(?:[^<>;{}()]|<[^<>;{}()]*>)*>)*)>\s*&?\s*(?!__named_list)\w*\s*[),]",
            front._without_literals(body),
        )
    }
    return held


def _refused(owner: str, spelled: str, why: str):
    from . import cpp_frontend as front

    return front.CppTranslationError(
        "<c++>", 0, f"{owner}'s initialiser list gives `{spelled}` {why}"
    )


class _Member:
    __slots__ = ("kind", "stars", "bounds", "referenced")

    def __init__(self, kind: str, stars: int, bounds: "list[str]", referenced: bool):
        self.kind, self.stars, self.bounds, self.referenced = kind, stars, bounds, referenced


def member_of(bare: str, owner: str, name: str) -> "_Member | None":
    """How the class declares that member."""

    from . import cpp_frontend as front, cpp_scopes

    head = next((one for one in front._CLASS_HEAD.finditer(bare) if one.group(2) == owner), None)
    if head is None:
        return None
    beside = re.fullmatch(r"__base(\d+)", name)
    if beside is not None:
        bases = front._bases_of(head)
        return _Member(bases[int(beside.group(1))], 0, [], False)
    try:
        closes = front._matching(bare, head.end() - 1) - 1
    except ValueError:
        return None
    start = head.end()
    region = cpp_scopes._Region("block", start, closes, cpp_scopes._closed_inside(bare, start, closes))
    seen = cpp_scopes._in_region(bare, region, name)
    if seen is None:
        return None
    kind = re.sub(
        r"\b(?:const|volatile|mutable|struct|class|enum|union|typename)\b", " ", seen.spelled
    )
    bounds: "list[str]" = []
    at = seen.at + len(name)
    for _each in range(seen.dimensions):
        opens = bare.index("[", at)
        at = bare.index("]", opens) + 1
        bounds.append(bare[opens + 1: at - 1].strip())
    return _Member(" ".join(kind.split()), seen.stars, bounds, seen.referenced)


class _Builder:
    """What builds one constructor's members from their braces."""

    def __init__(self, text: str, at: int, owner: str):
        from . import cpp_frontend as front

        self.front, self.text, self.at, self.owner = front, text, at, owner
        self.heads = {one.group(2): one for one in front._CLASS_HEAD.finditer(text)}

    def class_named(self, kind: str) -> "str | None":
        spelled = self.front._instantiated_spelling(kind) if "<" in kind else kind
        return spelled if spelled in self.heads else None

    def constructed(self, held: str) -> bool:
        return self.front._has_a_constructor(self.text, self.heads[held])

    def type_of(self, value: str) -> "str | None":
        read = self.front._deduced_type(value, self.text, self.at)
        if read is None:
            return None
        plain = re.sub(r"\b(?:const|volatile|struct)\b|&", " ", self.front._what_is_copied(read) or read)
        plain = " ".join(plain.replace("*", " * ").split())
        return self.front._instantiated_spelling(plain) if "<" in plain else plain

    def fits(self, value: str, element: str) -> bool:
        """Whether a list may hold `value` where it holds `element`s."""

        a_class = self.class_named(element)
        if value.startswith("{"):
            return a_class is not None or "*" not in element
        held = self.type_of(value)
        if held is None or held == element or held == a_class:
            return True
        words = held.split()
        if a_class is None:
            if "*" in element or "*" in words:
                return "*" in element and value in ("0", "((void *)0)")
            # A class where a number goes would have to be converted by an
            # operator of its own; a number or an enumerator is one already.
            return held not in self.heads
        takes = [
            one[0] for one in self.front._parameter_lists(self.text, a_class, a_class)
            if len(one) == 1 or len(one) > 1 and all("=" in rest for rest in one[1:])
        ]
        for one in takes:
            pointer = "*" in one
            named = re.sub(r"\b(?:const|volatile|struct)\b|[&*]", " ", one).split()
            if not named:
                continue
            if held in self.heads:
                if named[0] == held and not pointer:
                    return True
            elif pointer == ("*" in words) and named[0] not in self.heads:
                return True
        return False

    def element_of(self, held: str) -> "tuple[str, str] | None":
        """What fills a container of that class, and with what."""

        for filling in ("push_back", "insert"):
            for one in self.front._parameter_lists(self.text, held, filling):
                if len(one) != 1:
                    continue
                spelled = re.sub(r"\b(?:const|volatile|struct)\b|&", " ", one[0]).strip()
                named = re.sub(r"(?<=[\s*>])[A-Za-z_]\w*$", "", spelled).strip()
                if named and any(word not in _NUMBERS for word in spelled.split()[-1:]):
                    spelled = named
                return filling, " ".join(spelled.split())
        return None

    def a_list(self, held: str, values: "list[str]") -> bool:
        """Whether those values in braces are what a container is to hold."""

        found = self.element_of(held)
        return found is not None and bool(values) and all(
            self.fits(one, found[1]) for one in values
        )

    def plain(self, held: str, seen: "tuple[str, ...]" = ()) -> bool:
        """Whether C builds the class from a list exactly as C++ does."""

        head = self.heads[held]
        if head.group(3) or self.constructed(held):
            return False
        body = self.text[head.end(): self.front._matching(self.text, head.end() - 1) - 1]
        given, shared = self.front._members_given_and_shared(body)
        if given - shared:
            return False
        for name, spelled in self.front._members_declared(body):
            inner = self.class_named(re.sub(r"\b(?:const|volatile|struct)\b|\*", " ", spelled).strip())
            if name in shared or inner is None:
                continue
            declared = member_of(self.front._without_literals(self.text), held, name)
            if declared is not None and declared.stars:
                continue
            if inner in seen or not self.plain(inner, (*seen, held)):
                return False
        return True

    def tells_of_copies(self, held: str, seen: "tuple[str, ...]" = ()) -> bool:
        """Whether a program could see an object of that class copied."""

        if held in seen or held not in self.heads:
            return False
        head = self.heads[held]
        try:
            body = self.text[head.end(): self.front._matching(self.text, head.end() - 1) - 1]
        except ValueError:
            return False
        shipped = held.split("__")[0] in self.front._classes_shipped()
        if not shipped and re.search(
            rf"~\s*{re.escape(held)}\s*\(|(?<![\w~:]){re.escape(held)}\s*\(\s*(?:const\s+)?{re.escape(held)}\s*&",
            self.front._without_literals(body),
        ):
            return True
        return any(
            self.tells_of_copies(inner, (*seen, held))
            for _name, spelled in self.front._members_declared(body)
            for inner in [self.class_named(re.sub(r"\b(?:const|volatile|struct)\b|\*", " ", spelled).strip())]
            if inner is not None
        ) or any(self.tells_of_copies(one, (*seen, held)) for one in self.front._bases_of(head))

    def holds_an_object(self, values: "list[str]") -> bool:
        """Whether a value anywhere in the lists is itself of a class."""

        return any(
            self.holds_an_object(
                [each.strip() for each in self.front._split_arguments(one[1:-1]) if each.strip()]
            )
            if one.startswith("{") else self.type_of(one) in self.heads
            for one in values
        )

    # -- what is written -------------------------------------------------

    def named_values(self, held: str, values: "list[str]") -> "list[str]":
        """The values with a list given to a parameter of a class named for it."""

        if not any(one.startswith("{") for one in values):
            return values
        lists = [
            one for one in self.front._parameter_lists(self.text, held, held)
            if len(one) == len(values)
        ]
        written = []
        for index, value in enumerate(values):
            if value.startswith("{"):
                kinds = {
                    re.sub(
                        r"\b(?:const|volatile|struct)\b|&", " ",
                        re.sub(r"(?<=[\s&>])[A-Za-z_]\w*\s*$", "", one[index].strip()),
                    ).strip()
                    for one in lists
                }
                kind = self.class_named(kinds.pop()) if len(kinds) == 1 else None
                if kind is None:
                    raise _refused(
                        self.owner, f"{held}{{{', '.join(values)}}}",
                        "a list inside its braces, and which class that builds "
                        "cannot be told; write the class's name in front of it",
                    )
                value = f"{kind}{value}"
            written.append(value)
        return written

    def filled(self, place: str, held: str, values: "list[str]") -> str:
        """A container built from nothing at `place`, and what it holds put in."""

        standing = "__py2bin_place"
        found = self.element_of(held)
        written = (
            self.front._filled_from_a_list(self.text, held, standing, values)
            if found is not None and found[0] == "push_back"
            else self.front._filled_by_inserting(self.text, held, standing, values)
        )
        if written is None:
            raise _refused(
                self.owner, f"{place}{{{', '.join(values)}}}",
                f"a list {held} cannot be filled from; fill it in the constructor's body",
            )
        _declared, rest = written.split(";", 1)
        return f"new ((void *)&{place}) {held}();" + re.sub(
            rf"(?<!\w){standing}(?!\w)", lambda _one: place, rest
        )

    def value_at(self, place: str, kind: str, stars: int, value: str) -> str:
        """Statements that build what stands at `place` from one value."""

        held = None if stars else self.class_named(kind)
        inside = (
            [one.strip() for one in self.front._split_arguments(value[1:-1]) if one.strip()]
            if value.startswith("{") else None
        )
        if held is None:
            if inside is not None and len(inside) > 1:
                raise _refused(self.owner, f"{place}{value}", "several values, and it holds one")
            return f"{place} = {(inside or ['0'])[0] if inside is not None else value};"
        if inside is not None:
            return self.braces_at(place, held, inside)
        made = re.match(rf"{re.escape(held)}\s*(?=[({{])", value)
        if made is not None:
            closes = (
                self.front._closing_paren(value, made.end())
                if value[made.end()] == "(" else self.front._matching(value, made.end()) - 1
            )
            if closes == len(value) - 1:
                if value[made.end()] == "{":
                    return self.value_at(place, kind, 0, value[made.end():])
                return f"new ((void *)&{place}) {held}({value[made.end() + 1: closes]});"
        read = self.type_of(value)
        if read == held:
            return f"__py2bin_copy_into(&{place}, &({value}));"
        if not self.constructed(held) or read is None:
            raise _refused(
                self.owner, f"{place}{{{value}}}",
                f"a value whose type cannot be read, where a {held} is built; "
                f"write `{held}(...)` around it",
            )
        return f"new ((void *)&{place}) {held}({value});"

    def braces_at(self, place: str, held: str, values: "list[str]") -> str:
        """Statements that build a `held` at `place` from what braces hold."""

        if self.a_list(held, values):
            return self.filled(place, held, values)
        if self.constructed(held):
            given = ", ".join(self.named_values(held, values))
            return f"new ((void *)&{place}) {held}({given});"
        if len(values) == 1 and self.type_of(values[0]) == held:
            return f"__py2bin_copy_into(&{place}, &({values[0]}));"
        if self.plain(held) and not self.holds_an_object(values) and re.search(
            r"~\s*\w", self.text[
                self.heads[held].end(): self.front._matching(self.text, self.heads[held].end() - 1)
            ]
        ) is None:
            return (
                f"{{ {held} __py2bin_given = {{{', '.join(values) or '0'}}}; "
                f"{place} = __py2bin_given; }}"
            )
        head = self.heads[held]
        body = self.text[head.end(): self.front._matching(self.text, head.end() - 1) - 1]
        given, shared = self.front._members_given_and_shared(body)
        members = [one for one, _kind in self.front._members_declared(body) if one not in shared]
        bare = self.front._without_literals(self.text)
        declared = [member_of(bare, held, one) for one in members]
        if head.group(3) and not values and self.tells_of_copies(held):
            # Built from nothing where it stands: no copy for it to tell of.
            return f"new ((void *)&{place}) {held}();"
        if head.group(3) or any(one is None or one.referenced for one in declared) or (
            len(values) > len(members)
        ):
            if self.tells_of_copies(held):
                raise _refused(
                    self.owner, f"{place}{{{', '.join(values)}}}",
                    f"a list {held} is built from member by member, which is not "
                    f"done for a class of that shape; give {held} a constructor",
                )
            return (
                f"{{ {held} __py2bin_given{{{', '.join(values)}}}; "
                f"__py2bin_copy_into(&{place}, &__py2bin_given); }}"
            )
        written = []
        if any(one in given for one in members[len(values):]):
            # The rest have values of their own, which building it puts in.
            if any(
                self.class_named(one.kind) is not None and not one.stars
                for one in declared[: len(values)]
            ) and self.tells_of_copies(held):
                raise _refused(
                    self.owner, f"{place}{{{', '.join(values)}}}",
                    f"fewer values than {held} has members, and the rest have "
                    f"values of their own; name every one",
                )
            written.append(f"new ((void *)&{place}) {held}();")
            for name, one, value in zip(members, declared, values):
                if one.bounds or value.startswith("{"):
                    written.append(self.member_at(f"{place}.{name}", one, value))
                else:
                    written.append(f"{place}.{name} = {value};")
            return " ".join(written)
        for index, (name, one) in enumerate(zip(members, declared)):
            value = values[index] if index < len(values) else "{}"
            written.append(self.member_at(f"{place}.{name}", one, value))
        return " ".join(written)

    def member_at(self, place: str, member: _Member, value: str) -> str:
        if not member.bounds:
            return self.value_at(place, member.kind, member.stars, value)
        inside = value[1:-1].strip() if value.startswith("{") else value
        return self.array_at(place, member, inside)

    def array_at(self, place: str, member: _Member, inside: str) -> str:
        """An array built where it stands from what its braces hold."""

        held = None if member.stars else self.class_named(member.kind)
        if held is None or self.plain(held) and not self.holds_an_object(
            [one.strip() for one in self.front._split_arguments(inside) if one.strip()]
        ):
            shape = "".join(f"[{one}]" for one in member.bounds)
            values = [one.strip() for one in self.front._split_arguments(inside) if one.strip()]
            # `const char *names[1]{"a"}` is a list of one, not a string.
            listed = _listed(values) if not member.stars else f"{{{', '.join(values) or '0'}}}"
            return (
                f"{{ {member.kind} {'*' * member.stars}__py2bin_given{shape} = {listed}; "
                f"unsigned char *__py2bin_to = (unsigned char *)&{place}; "
                f"unsigned char *__py2bin_from = (unsigned char *)&__py2bin_given; "
                f"for (unsigned long __py2bin_at = 0; __py2bin_at < sizeof(__py2bin_given); ++__py2bin_at) "
                f"{{ __py2bin_to[__py2bin_at] = __py2bin_from[__py2bin_at]; }} }}"
            )
        values = [one.strip() for one in self.front._split_arguments(inside) if one.strip()]
        many = self.front._folded_integer(member.bounds[0], self.text)
        inner = [self.front._folded_integer(one, self.text) for one in member.bounds[1:]]
        if inner and many is not None and None not in inner:
            rows = self.front._rows_of_a_list(values, inner)
            if rows is not None and len(rows) <= many <= 64:
                below = _Member(member.kind, 0, member.bounds[1:], False)
                return " ".join(
                    self.array_at(
                        f"{place}[{index}]", below,
                        rows[index][1:-1] if index < len(rows) else "",
                    )
                    for index in range(many)
                )
        if len(member.bounds) != 1 or many is None or many < len(values) or many > 64 and len(values) < many:
            raise _refused(
                self.owner, f"{place}{{{inside}}}",
                "a list, and it is an array of objects whose room could not be "
                "read; fill it in the constructor's body",
            )
        return " ".join(
            self.value_at(
                f"{place}[{index}]", member.kind, 0,
                values[index] if index < len(values) else "{}",
            )
            for index in range(many)
        )


def built_in_place(text: str) -> str:
    """Each entry whose braces were carried this far, given its meaning."""

    from . import cpp_frontend as front

    text = _values_put_in_constructors(text)
    if IN_BRACES not in text:
        return text
    pattern = re.compile(
        rf"({front._MEMBER_INIT}|{front._BASE_INIT})\s*\(\s*(?:([A-Za-z_]\w*)\s*,\s*)?(?={IN_BRACES}\s*\()"
    )
    searched = len(text)
    # Last first: what is written in place of one moves nothing before it.
    for found in reversed(list(pattern.finditer(front._without_literals(text)))):
        bare = front._without_literals(text)
        closes = front._closing_paren(bare, bare.index("(", found.start()))
        values = opened(text[found.end(): closes])
        if values is None:
            continue
        end = re.compile(r"\s*;").match(bare, closes + 1)
        end = end.end() if end is not None else closes + 1
        owner = front._enclosing_class(text, found.start())
        if owner is None:
            continue
        builder = _Builder(text, found.start(), owner)
        if found.group(1) == front._BASE_INIT:
            bases = front._bases_of(builder.heads[owner]) if owner in builder.heads else []
            written = _a_base(builder, bases[0] if bases else "", values)
        else:
            written = _a_member(builder, bare, found.group(2), values)
        text = text[: found.start()] + written + text[end:]
    return text


def _values_put_in_constructors(text: str) -> str:
    """`std::map<int, int> m{{1, 2}};` on a member, said by each constructor.

    What a member is given where it is declared is what a constructor that
    does not name it builds it with. Most of those are read where the
    constructors are written out; a container filled by `insert`, an
    aggregate holding objects and an array of objects are built here, as an
    entry with the same braces is.
    """

    from . import cpp_frontend as front

    done: "set[tuple[str, str]]" = set()
    while True:
        bare = front._without_literals(text)
        change = None
        for owner, opens, closes, _inherits in front._class_definitions(bare):
            level = front._at_its_own_level(bare[opens + 1: closes - 1])
            for given in re.finditer(
                r"(?<![\w.>:])([A-Za-z_]\w*)\s*(?:\[[^\[\]]*\]\s*)*(?:=\s*)?\{\s*\}\s*;", level
            ):
                name = given.group(1)
                if (owner, name) in done or front._is_a_template_pattern(
                    bare, max(bare.rfind(one, 0, opens) for one in ("class ", "struct "))
                ):
                    continue
                done.add((owner, name))
                member = member_of(bare, owner, name)
                if member is None or member.stars or member.referenced:
                    continue
                brace = opens + 1 + level.index("{", given.start())
                after = front._matching(bare, brace)
                builder = _Builder(text, brace, owner)
                held = builder.class_named(member.kind)
                if held is None or held == owner:
                    continue
                values = [
                    one.strip() for one in front._split_arguments(text[brace + 1: after - 1])
                    if one.strip()
                ]
                if not values:
                    continue
                if member.bounds:
                    if builder.plain(held):
                        continue
                elif builder.constructed(held):
                    found = builder.element_of(held)
                    if found is None or found[0] != "insert" or not builder.a_list(held, values):
                        continue
                elif builder.plain(held) and not builder.holds_an_object(values):
                    continue
                written = _a_member(builder, bare, name, values)
                change = (owner, name, opens + 1 + given.end(1), after, written, closes)
                break
            if change is not None:
                break
        if change is None:
            return text
        owner, name, start, end, written, closes = change
        shape = re.match(r"\s*(?:\[[^\[\]]*\]\s*)*", bare[start:end]).end()
        edits = [(start + shape, end, ""), *_said_by_each(text, bare, owner, name, written, closes)]
        for one, two, new in sorted(edits, reverse=True):
            text = text[:one] + new + text[two:]


def _said_by_each(
    text: str, bare: str, owner: str, name: str, written: str, closes: int
) -> "list[tuple[int, int, str]]":
    """`written` at the head of each constructor of `owner` that leaves the
    member out; in one of its own where the class writes none."""

    from . import cpp_frontend as front

    if not front._has_a_constructor(text, front._class_body_of(text, owner)):
        return [(closes - 1, closes - 1, f" public: {owner}() {{ {written} }} ")]
    places = []
    for head in re.finditer(rf"(?<![\w.>~]){re.escape(owner)}\s*\(", bare):
        shut = front._closing_paren(bare, head.end() - 1)
        body = re.compile(r"\s*\{").match(bare, shut + 1) if shut > 0 else None
        if body is None or not (
            front._enclosing_class(text, head.start()) == owner
            or re.search(rf"(?<!\w){re.escape(owner)}\s*::\s*$", bare[: head.start()])
        ):
            continue
        said = text[body.end(): front._matching(bare, body.end() - 1)]
        if front._DELEGATE_INIT in said or re.search(
            rf"{front._MEMBER_INIT}\s*\(\s*{re.escape(name)}\s*,", said
        ):
            continue
        places.append((body.end(), body.end(), f" {written} "))
    return places


def _a_base(builder: _Builder, kind: str, values: "list[str]") -> str:
    front = builder.front
    held = builder.class_named(kind)
    if held is None:
        raise _refused(builder.owner, f"{kind}{{...}}", "braces, and it is not a class seen here")
    if builder.a_list(held, values):
        raise _refused(
            builder.owner, f"{kind}{{{', '.join(values)}}}",
            "a list for a base to hold, which is not done; fill it in the constructor's body",
        )
    if builder.constructed(held):
        return f"{front._BASE_INIT}({', '.join(builder.named_values(held, values))});"
    if not values:
        return f"{front._BASE_INIT}();"
    if len(values) == 1 and builder.type_of(values[0]) == held:
        return f"{front._BASE_INIT}({values[0]});"
    raise _refused(
        builder.owner, f"{kind}{{{', '.join(values)}}}",
        f"values for a base with no constructor, which is not done; give {kind} one",
    )


def _a_member(builder: _Builder, bare: str, name: str, values: "list[str]") -> str:
    front = builder.front

    def plainly(value: str) -> str:
        return f"{front._MEMBER_INIT}({name}, {value});"

    member = member_of(bare, builder.owner, name)
    if member is None:
        if builder.class_named(name) is not None:
            # A shared base, named by the class that owns it.
            return plainly(", ".join(builder.named_values(name, values)))
        if len(values) > 1:
            raise _refused(
                builder.owner, f"{name}{{{', '.join(values)}}}",
                "several values, and what it is could not be read",
            )
        return plainly(values[0] if values else "0")
    place = f"this->{name}"
    if member.referenced:
        if len(values) != 1:
            raise _refused(builder.owner, f"{name}{{{', '.join(values)}}}", "other than one object to name")
        return plainly(values[0])
    if member.bounds:
        return f"{builder.array_at(place, member, ', '.join(values))} {plainly(BUILT_THERE)}"
    held = None if member.stars else builder.class_named(member.kind)
    if held is None:
        if len(values) > 1 or values and values[0].startswith("{"):
            raise _refused(builder.owner, f"{name}{{{', '.join(values)}}}", "several values, and it holds one")
        return plainly(values[0] if values else "0")
    if not builder.a_list(held, values):
        if builder.constructed(held):
            return plainly(", ".join(builder.named_values(held, values)))
        if len(values) == 1 and builder.type_of(values[0]) == held:
            return plainly(values[0])
    return f"{builder.braces_at(place, held, values)} {plainly(BUILT_THERE)}"


_A_STATIC = re.compile(r"(?<![\w.>])(inline\s+)?static\b")


def statics_given_with_equals(text: str) -> str:
    """`static constexpr double k{0.25};` in a class as `... k = 0.25;`.

    And `const int K::out{11};` outside it. The two say the same thing, and
    everything that reads a static member reads the second.
    """

    from . import cpp_frontend as front

    if "static" not in text:
        return text
    code = front._without_literals(text)
    edits: "list[tuple[int, int, str]]" = []
    classes = list(front._class_definitions(code))
    names = {one[0] for one in classes}

    def given(start: int, end: int, inline: bool = False) -> None:
        """The declaration `start`..`end`, each of whose names may be given
        its value in braces: `static constexpr double q{1.5}, r{2.5};`."""

        if code.find("{", start, end) < 0 and not inline:
            return
        kind = ""
        at = start
        for part in front._split_at_the_top(code[start:end]):
            opens = part.find("{")
            head = part if opens < 0 else part[:opens]
            named = re.search(
                r"([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)$", re.split(r"=(?!=)", head)[0]
            )
            if named is None or "(" in re.sub(r"<[^;{}]*>", "", head[: named.start()]):
                return
            if not kind:
                kind = re.sub(
                    r"\b(?:inline|static|const|constexpr|volatile|thread_local|struct|class|enum)\b",
                    " ", re.sub(r"(?:[A-Za-z_]\w*(?:\s*<[^<>]*>)?\s*::\s*)$", "", head[: named.start()]),
                ).strip()
                if not kind:
                    return
                stars = kind[len(kind.rstrip("*& ")):]
                kind = kind.rstrip("*& ")
            else:
                stars = head[: named.start()].strip()
            if opens >= 0 and part.rstrip().endswith("}") and "=" not in head:
                closes = at + len(part.rstrip())
                if front._matching(code, at + opens) != closes:
                    return
                written = value_of(
                    kind, bool(stars), bool(named.group(2)), text[at + opens + 1: closes - 1]
                )
                edits.append((at + len(head.rstrip()), closes, f" {written}"))
            elif inline and "=" not in part and not part.rstrip().endswith("}"):
                # Defined where it stands, from nothing.
                spot = at + len(part.rstrip())
                edits.append((spot, spot, f" {value_of(kind, bool(stars), bool(named.group(2)), '')}"))
            at += len(part) + 1

    def value_of(kind: str, pointed: bool, array: bool, inside: str) -> str:
        values = [one.strip() for one in front._split_arguments(inside) if one.strip()]
        if array:
            return f"= {_listed(values)}" if not pointed else f"= {{{', '.join(values) or '0'}}}"
        word = re.sub(r"^std\s*::\s*", "", kind).split("<")[0].strip()
        if pointed or all(one in _NUMBERS for one in kind.split()):
            return f"= {values[0] if values else '0'}"
        if not values:
            # Nothing, which for an object is no arguments.
            return f"= {kind}()"
        built = word in names and "<" not in kind and any(
            front._has_a_constructor(text, one)
            for one in front._CLASS_HEAD.finditer(text) if one.group(2) == word
        )
        if built and not takes_a_list(text, word) and not values[0].startswith("{"):
            return f"= {kind}({', '.join(values)})"
        if len(values) == 1 and "<" not in kind and word not in names and not values[0].startswith("{"):
            return f"= {values[0]}"
        return f"= {{{', '.join(values)}}}"

    def objects_outside(name: str, opens: int, start: int, end: int, closes: int, before: int) -> None:
        """An `inline static` container given a list, defined after the class.

        What builds an object before `main` reads the declarations of the
        file, and a list there is one it knows how to fill a container from.
        """

        lead = re.match(
            r"static\s+(?:const\s+)?([A-Za-z_][\w:]*\s*<[^;{}()=]*>)\s*([A-Za-z_]\w*)\s*(?==|\{|$)",
            code[start:end],
        )
        after = re.compile(r"\s*;").match(code, closes)
        if lead is None or after is None or front._depth_at(code, closes) != 0 and not re.search(
            r"\bnamespace\b[^;{}()]*$", code[: front._enclosing_brace(code, closes)]
        ) or front._is_a_template_pattern(code, opens):
            return
        value = text[start + lead.end(): end].strip().removeprefix("=").strip()
        if value and not value.startswith("{"):
            return
        del edits[before:]
        edits.append((start + lead.end(), end, ""))
        edits.append((
            after.end(), after.end(),
            f" {text[start + len('static'): start + lead.start(1)].strip()} {lead.group(1)} "
            f"{name}::{lead.group(2)}{' = ' + value if value.strip('{} ') else ''};",
        ))

    def ends_at(start: int) -> int:
        end = front._end_of_the_statement(code, start)
        while end > start and text[end - 1].isspace():
            end -= 1
        return end

    for name, opens, closes, _inherits in classes:
        began = max(
            one.start() for one in re.finditer(r"\b(?:class|struct)\b", code[max(0, opens - 400): opens])
        ) + max(0, opens - 400)
        flat = front._bodies_blanked(code[opens + 1: closes - 1])
        for found in _A_STATIC.finditer(flat):
            start = opens + 1 + found.start()
            if found.group(1):
                # What takes a static out of its class takes it from the word
                # `static` on, and one object is what `inline` asks for.
                edits.append((start, start + len(found.group(1)), ""))
            start += len(found.group(1) or "")
            end = ends_at(start)
            if start < end < closes:
                before = len(edits)
                given(start, end, bool(found.group(1)))
                if found.group(1):
                    objects_outside(name, began, start, end, closes, before)
    level = front._bodies_blanked(code)
    for found in re.finditer(
        r"(?m)(?:^|(?<=[;{}]))[ \t]*((?:[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?[\s*&]+)+)"
        r"([A-Za-z_]\w*)(?:\s*<[^<>;{}()]*>)?\s*::\s*[A-Za-z_]\w*\s*(?:\[[^\]]*\]\s*)*\{",
        level,
    ):
        if found.group(2) in names:
            end = ends_at(found.start(1))
            if end > found.start(1):
                given(found.start(1), end)
    # Several may go after one class, and are built in the order written.
    placed: "dict[tuple[int, int], str]" = {}
    for start, end, new in dict.fromkeys(edits):
        placed[start, end] = placed.get((start, end), "") + new
    for (start, end), new in sorted(placed.items(), reverse=True):
        text = text[:start] + new + text[end:]
    return text
