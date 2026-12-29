"""`new` handed a brace list, and `new T()` where T is built from nothing.

C++ makes storage and builds the object in it, all in one expression that can
stand anywhere: an arm of a conditional, a member's initialiser, an element
of a list. C has no such expression and a call is the only thing that is one,
so each is written out as a function. What the list holds is worked out where
it is written and handed over; each member is built inside, where it stands,
from its own value and in its own order.

An object of a class the program wrote is built from what its constructor
takes and never copied in: a copy is an object more than C++ makes, and a
constructor that prints would say so. Where the list's own order would be
lost - something is worked out after an object the program can watch has been
built - the function is written in steps, one call inside the next.
"""

from __future__ import annotations

from . import cpp_parts
from . import patterns as re

_WORDS = r"(?:(?:unsigned|signed|long|short)\s+)*"

#: `new T{`, `new T(` and `new T[`, with the type as it is spelled once the
#: templates are written out.
_MADE = re.compile(
    rf"\bnew\s+(?:const\s+)?({_WORDS}[A-Za-z_]\w*(?:\s*\*)*)\s*([\[{{(])"
)

#: `new (room) T{`, whose storage is there already.
_PLACED = re.compile(r"\bnew\s*\(")
_PLACED_KIND = re.compile(rf"\s*(?:const\s+)?({_WORDS}[A-Za-z_]\w*)\s*\{{")

#: A value that says the same thing wherever it is written.
_LITERAL = re.compile(
    r"[-+]?\s*(?:\d[\w.]*(?:[eE][-+]\d+)?[fFlLuU]*|\.\d+\w*)|true|false|nullptr|NULL"
    # `true` and `false`, as they are spelled by the time this reads them.
    r"|\(\(_Bool\)[01]\)"
    r"|[LuU8]*'(?:[^'\\]|\\.)*'|(?:[LuU8]*\"(?:[^\"\\]|\\.)*\"\s*)+"
)
_STRING = re.compile(r"[LuU8]*\"(?:[^\"\\]|\\.)*\"")

#: What makes a value more than a reading of something: a call, a change.
_DOES_SOMETHING = re.compile(r"[(]|\+\+|--|(?<![=!<>])=(?!=)|\bnew\b")

#: What a constructor's declaration may stand behind in a class's body.
_BEFORE_A_CONSTRUCTOR = re.compile(r"(?:^|[;{}:]|\b(?:explicit|inline|constexpr))\s*$")

_CHARACTERS = frozenset(("char", "signed char", "unsigned char", "wchar_t"))

#: How many of these one program is let ask for.
_ROUNDS = 20000


class _NotRead(Exception):
    """A list this cannot build exactly as C++ would, and why."""


def _plain(spelled: str) -> str:
    return " ".join(
        re.sub(r"\b(?:const|volatile|struct|class|mutable)\b", " ", spelled).split()
    )


class _Unit:
    """The program's text and what is read of it, until it changes."""

    def __init__(self, front, text: str):
        self.front = front
        self.text = text
        self.bare = front._without_literals(text)
        self.heads = {}
        for head in front._CLASS_HEAD.finditer(self.bare):
            self.heads.setdefault(head.group(2), head)

    def body(self, name: str) -> "tuple[int, int]":
        head = self.heads[name]
        return head.end(), self.front._matching(self.bare, head.end() - 1) - 1

    def after(self, name: str) -> int:
        """Just past the declaration that defines the class."""

        end = self.bare.find(";", self.body(name)[1])
        return end + 1 if end >= 0 else len(self.text)

    def constructed(self, name: str) -> bool:
        start, end = self.body(name)
        level = self.front._at_its_own_level(self.bare[start:end])
        return any(
            _BEFORE_A_CONSTRUCTOR.search(level[: one.start()]) is not None
            for one in re.finditer(rf"(?<![.\w>~]){re.escape(name)}\s*\(", level)
        )

    def bases(self, name: str) -> "list[str]":
        return [
            re.sub(r"\b(?:public|private|protected|virtual)\b", " ", one).strip()
            for one in (self.heads[name].group(3) or "").split(",")
            if one.strip()
        ]

    def aggregate(self, name: str) -> bool:
        """Whether C++ fills the class in from a list, member by member."""

        start, end = self.body(name)
        return not (
            self.constructed(name)
            or re.search(
                r"(?<!\w)virtual(?!\w)",
                f"{self.heads[name].group(3) or ''} "
                + self.front._at_its_own_level(self.bare[start:end]),
            )
            or any(
                one not in self.heads or not self.aggregate(one)
                for one in self.bases(name)
            )
        )

    def gives_values(self, name: str) -> bool:
        """Whether a member, or one of a member's, has a value of its own."""

        start, end = self.body(name)
        inside = self.text[start:end]
        if self.front._members_given_and_shared(inside)[0]:
            return True
        held = [
            _plain(spelled) for _member, spelled in self.front._members_declared(inside)
        ] + self.bases(name)
        return any(
            one in self.heads and self.aggregate(one) and self.gives_values(one)
            for one in held
        )

    def built_by_running(self, name: str) -> bool:
        """Whether making one from a list is more than C's initialiser does."""

        start, end = self.body(name)
        inside = self.text[start:end]
        if self.bases(name) or self.front._members_given_and_shared(inside)[0]:
            return True
        for _member, spelled in self.front._members_declared(inside):
            kind = _plain(spelled).replace("*", " ").strip()
            pointed = "*" in spelled and not getattr(spelled, "array", 0)
            if kind in self.heads and not pointed and (
                not self.aggregate(kind) or self.built_by_running(kind)
            ):
                return True
        return False

    def settled(self, spelled: str) -> "tuple[str, bool]":
        """A type through its typedefs, and whether it is a class."""

        kind = _plain(spelled)
        for _step in range(20):
            if "&" in kind:
                raise _NotRead("a member that is a reference")
            if "*" in kind:
                return kind, False
            if kind in self.heads:
                return kind, True
            if self.front._ARITHMETIC_TYPE.match(kind) or re.search(
                rf"(?<!\w)enum\s+(?:class\s+)?{re.escape(kind)}(?!\w)", self.bare
            ):
                return kind, False
            named = re.search(
                rf"(?<!\w)typedef\s+([^;{{}}]*?)(?<!\w){re.escape(kind)}\s*(\)[^;]*)?;",
                self.bare,
            )
            if named is None:
                break
            if named.group(2) or "(" in named.group(1):
                return kind, False
            kind = _plain(named.group(1))
        raise _NotRead(f"a member of the type `{spelled}`")

    def seen_by_the_program(self, name: str) -> bool:
        """Whether how many of these are made can be told by the program."""

        if name in self.front._classes_shipped():
            return False
        start, end = self.body(name)
        level = self.front._at_its_own_level(self.bare[start:end])
        if self.constructed(name) or re.search(rf"~\s*{re.escape(name)}\s*\(", level):
            # One a shipped template was copied into is py2bin's as well.
            return not any(
                name.startswith(f"{one}__") for one in self.front._classes_shipped()
            )
        for _member, spelled in self.front._members_declared(self.text[start:end]):
            kind = _plain(spelled)
            if kind in self.heads and self.seen_by_the_program(kind):
                return True
        return bool(self.heads[name].group(3))


class _Maker:
    """The function one `new` becomes, written as its list is read."""

    def __init__(self, unit: _Unit, at: int, made: str, answered: bool = False):
        self.unit = unit
        self.front = unit.front
        self.at = at
        self.made = made
        self.steps: "list[tuple[list[str], list[str], list[str]]]" = []
        self.parameters: "list[str]" = []
        self.handed: "list[str]" = []
        self.lines: "list[str]" = []
        #: Whether something the program can watch has been built.
        self.watched = False
        #: A member's own value, read where the class is and not passed.
        self.within: "int | None" = None
        self.count = 0
        #: The object is what the function answers, and not storage of its
        #: own: nothing has made that zero.
        self.answered = answered
        self.root = "py2bin_made_here"
        #: What stands of it so far, for a step that goes on from another's.
        self.parts: "list[tuple[str, str]]" = []
        self.before = [0]

    # -- what is handed over -------------------------------------------------

    def step(self) -> None:
        self.steps.append((self.parameters, self.handed, self.lines))
        self.before.append(len(self.parts))
        self.parameters, self.handed, self.lines = [], [], []
        self.watched = False

    def handing(self, declared: str, value: str) -> str:
        if self.within is not None:
            return value
        if self.watched and _DOES_SOMETHING.search(self.front._without_literals(value)):
            self.step()
        name = f"__given_{self.count}"
        self.count += 1
        self.parameters.append(declared.replace("@", name))
        self.handed.append(value)
        return name

    def read(self, value: str) -> "tuple[str, bool]":
        """The type a value has, settled, and whether that is a class."""

        held = self.front._deduced_type(
            value, self.unit.text, self.at if self.within is None else self.within
        )
        if held is None:
            raise _NotRead(f"`{value}`, whose type py2bin cannot tell here")
        held = self.front._what_is_copied(held)
        return self.unit.settled(held.replace("&", " "))

    def object(self, value: str, kind: str) -> str:
        """An object of a class, handed over by reference."""

        taken = re.match(rf"{self.front._TAKEN}(?:__\w+)?\s*\(", value)
        if taken is not None and self.front._closing_paren(value, taken.end() - 1) == len(value) - 1:
            inside = self.handing(f"{kind} &@", value[taken.end(): -1].strip())
            return f"{self.front._TAKEN}__{kind}({inside})"
        if self.front._AN_OBJECT_THERE.fullmatch(value):
            return self.handing(f"const {kind} &@", value)
        if self.unit.seen_by_the_program(kind):
            raise _NotRead(
                f"`{value}`, a {kind} a call answers, which C++ builds in its place"
            )
        return f"{self.front._TAKEN}__{kind}({self.handing(f'{kind} &@', value)})"

    # -- what is built -------------------------------------------------------

    def address(self, place: str) -> str:
        if place == f"(*{self.root})" and not self.answered:
            return self.root
        return f"&{place}"

    def member(self, place: str, name: str) -> str:
        if place == f"(*{self.root})":
            return f"{self.root}->{name}"
        return f"{place}.{name}"

    def constructed(self, place: str, kind: str, values: "list[str]") -> None:
        given = [
            self.argument(kind, values, index) for index in range(len(values))
        ]
        self.lines.append(
            f"new ((void *){self.address(place)}) {kind}({', '.join(given)});"
        )
        self.watched = self.watched or self.unit.seen_by_the_program(kind)
        self.stands(place, kind)

    def stands(self, place: str, kind: str) -> None:
        """One part of the whole is there, should a later one throw."""

        if place != f"(*{self.root})":
            self.lines.append(cpp_parts.part(place, kind))
            self.parts.append((place, kind))

    def argument(self, kind: str, values: "list[str]", index: int) -> str:
        value = values[index]
        if _LITERAL.fullmatch(value):
            return value
        if value.startswith("{"):
            raise _NotRead(f"`{value}` as an argument of {kind}'s constructor")
        takes = {
            _plain(re.sub(r"(?<=[\s*&])[A-Za-z_]\w*\s*$", "", one[index].split("=")[0]))
            for one in self.front._parameter_lists(self.unit.text, kind, kind)
            if len(one) >= len(values)
            and all("=" in later for later in one[len(values):])
        }
        if len(takes) == 1:
            wanted = next(iter(takes))
            if "&" not in wanted and "(" not in wanted:
                try:
                    held, a_class = self.unit.settled(wanted)
                except _NotRead:
                    a_class = True
                if not a_class:
                    return self.handing(self.declared(held), value)
        held, a_class = self.read(value)
        if a_class:
            return self.object(value, held)
        # One the constructor keeps hold of is the program's own, and not
        # the copy of it this function is handed.
        types = [held if one == index else "" for one in range(len(values))]
        held = self.front._handed_by_reference(
            values, types, self.unit.text, kind,
            self.at if self.within is None else self.within,
        )[index]
        return self.handing(self.declared(held), value)

    @staticmethod
    def declared(kind: str) -> str:
        """A parameter of that type, `@` where its name goes."""

        if "(*)" in kind:
            return kind.replace("(*)", "(*@)", 1)
        return f"{kind} @"

    def listed(self, value: str) -> "list[str]":
        return [one.strip() for one in self.front._split_arguments(value) if one.strip()]

    def build(self, place: str, spelled: str, value: "str | None") -> None:
        """One object in its place, from the value written for it."""

        kind, a_class = self.unit.settled(spelled)
        if value is not None:
            value = value.strip()
        inside = None
        if value is not None and value.startswith("{"):
            inside = value[1:-1].strip()
        if not a_class:
            if inside is not None:
                if len(self.listed(inside)) > 1:
                    raise _NotRead(f"`{value}` for one {kind}")
                value = inside or None
            if value is not None:
                # Handed over before the line is written: that may begin a step.
                if not _LITERAL.fullmatch(value):
                    value = self.handing(self.declared(kind), value)
                self.lines.append(f"{place} = {value};")
            elif self.answered:
                self.lines.append(f"{place} = 0;")
            return
        if value is None or inside == "":
            if self.answered and self.unit.aggregate(kind):
                # Each member by itself: what the class writes no value for
                # is a zero, and no constructor puts one there.
                self.members(place, kind, [])
            else:
                self.constructed(place, kind, [])
            return
        if inside is None:
            spelled_out = re.match(rf"{re.escape(kind)}\s*([({{])", value)
            if spelled_out is not None:
                opened = spelled_out.end() - 1
                shut = (
                    self.front._closing_paren(value, opened)
                    if value[opened] == "("
                    else self.front._matching(self.front._without_literals(value), opened) - 1
                )
                if shut == len(value) - 1:
                    if value[opened] == "{":
                        self.build(place, kind, value[opened:])
                        return
                    values = self.listed(value[opened + 1: shut])
                    if len(values) != 1 or not self.is_one(values[0], kind):
                        self.constructed(place, kind, values)
                        return
                    value = values[0]
            if self.is_one(value, kind):
                given = self.object(value, kind)
                self.lines.append(f"__py2bin_copy_into({self.address(place)}, &({given}));")
                self.watched = self.watched or self.unit.seen_by_the_program(kind)
                self.stands(place, kind)
                return
            if self.unit.aggregate(kind):
                raise _NotRead(f"`{value}` for a {kind}")
            self.constructed(place, kind, [value])
            return
        values = self.listed(inside)
        if self.unit.aggregate(kind):
            if len(values) == 1 and not values[0].startswith("{") and self.is_one(values[0], kind):
                self.build(place, kind, values[0])
                return
            left = self.members(place, kind, values)
            if left:
                raise _NotRead(f"more values than {kind} has members")
            return
        # `string t{"dflt"}`: characters it is built from, not one of them.
        whole = _STRING.fullmatch(values[0]) is not None and self.front._takes_characters(
            self.unit.text, kind
        )
        if self.front._takes_push_back(self.unit.text, kind) and not whole:
            self.filled(place, kind, values)
            return
        if (
            self.front._takes_insert(self.unit.text, kind) and not whole
            or not self.unit.constructed(kind)
        ):
            raise _NotRead(f"a list of elements for a {kind}")
        self.constructed(place, kind, values)

    def is_one(self, value: str, kind: str) -> bool:
        if _LITERAL.fullmatch(value) or value.startswith("{"):
            return False
        try:
            return self.read(value) == (kind, True)
        except _NotRead:
            if self.unit.aggregate(kind):
                raise
            # One constructor to take it, of something that is not a class:
            # what is handed is told by that.
            return False

    def filled(self, place: str, kind: str, values: "list[str]") -> None:
        """A container given its elements, each pushed in its turn."""

        takes = {
            _plain(re.sub(r"(?<=[\s*&])[A-Za-z_]\w*\s*$", "", one[0]).replace("&", " "))
            for one in self.front._parameter_lists(self.unit.text, kind, "push_back")
            if len(one) == 1
        }
        if len(takes) != 1:
            raise _NotRead(f"a list of elements for a {kind}")
        element, a_class = self.unit.settled(next(iter(takes)))
        if a_class and self.unit.seen_by_the_program(element):
            raise _NotRead(f"a list of {element} for a {kind}")
        self.constructed(place, kind, [])
        for one in values:
            if _LITERAL.fullmatch(one):
                given = one
            elif not a_class:
                given = self.handing(self.declared(element), one)
            elif self.is_one(one, element):
                given = self.object(one, element)
            else:
                raise _NotRead(f"`{one}` for an element of a {kind}")
            self.lines.append(f"{place}.push_back({given});")

    def members(self, place: str, kind: str, values: "list[str]") -> "list[str]":
        """An aggregate's members from their values; what is left of those."""

        start, end = self.unit.body(kind)
        inside = self.unit.text[start:end]
        given, shared = self.front._members_given_and_shared(inside)
        level = self.front._at_its_own_level(self.unit.bare[start:end])
        members = [
            one for one in self.front._members_declared(inside) if one[0] not in shared
        ]
        if re.search(r"(?<!\w)union(?!\w)|:\s*\d", level):
            raise _NotRead(f"{kind}, which holds a union or a bit-field")
        values = list(values)
        for one in self.unit.bases(kind):
            # A base is filled in ahead of the members, as if it were one.
            if values and values[0].startswith("{"):
                if self.members(place, one, self.listed(values.pop(0)[1:-1])):
                    raise _NotRead(f"more values than {one} has members")
            elif values and not _LITERAL.fullmatch(values[0]) and self.read(values[0])[1]:
                raise _NotRead(f"`{values[0]}` for the base {one} of a {kind}")
            else:
                values = self.members(place, one, values)
        for name, spelled in members:
            where = self.member(place, name)
            bounds = self.bounds(name, level, inside) if "*" in spelled else []
            element = spelled
            for _bound in bounds:
                element = element.rstrip()[:-1]
            if not values:
                if name in given:
                    self.by_default(kind, name, where, element, bounds, inside, level, members)
                elif bounds:
                    self.array(where, element, bounds, [])
                else:
                    self.build(where, element, None)
                continue
            if bounds:
                first = values.pop(0)
                if first.startswith("{"):
                    self.array(where, element, bounds, self.listed(first[1:-1]))
                elif _STRING.fullmatch(first) and len(bounds) == 1:
                    self.array(where, element, bounds, [first])
                else:
                    raise _NotRead(f"`{first}` for the array {kind}::{name}")
                continue
            settled, a_class = self.unit.settled(element)
            if (
                a_class and self.unit.aggregate(settled)
                and not values[0].startswith("{")
                and not re.match(rf"{re.escape(settled)}\s*[({{]", values[0])
                and not self.is_one(values[0], settled)
            ):
                # The braces of a member's own left out, which C++ allows:
                # it takes as many of the values as it has members.
                values = self.members(where, settled, values)
                continue
            self.build(where, element, values.pop(0))
        return values

    def bounds(self, name: str, level: str, inside: str) -> "list[str]":
        found = re.search(rf"(?<![\w.>]){re.escape(name)}\s*((?:\[[^\]]*\]\s*)+)[;,={{]", level)
        if found is None:
            return []
        return re.findall(r"\[([^\]]*)\]", inside[found.start(1): found.end(1)])

    def array(
        self, place: str, element: str, bounds: "list[str]", values: "list[str]",
        row: bool = False,
    ) -> None:
        kind, a_class = self.unit.settled(element)
        if self.answered and not row and not a_class:
            # What the list says nothing of is a zero.
            at = f"__at_{len(self.lines)}"
            self.lines.append(
                f"for (unsigned long {at} = 0; {at} < sizeof({place}); ++{at})"
                f" {{ ((unsigned char *)&{place})[{at}] = 0; }}"
            )
        if len(values) == 1 and _STRING.fullmatch(values[0]) and len(bounds) == 1 and kind in _CHARACTERS:
            at = f"__at_{len(self.lines)}"
            self.lines.append(
                f"for (unsigned long {at} = 0; {at} < sizeof({values[0]}) / sizeof({kind})"
                f" && {at} < (unsigned long)({bounds[0]}); ++{at})"
                f" {{ {place}[{at}] = {values[0]}[{at}]; }}"
            )
            return
        for index, value in enumerate(values):
            if len(bounds) > 1:
                if not value.startswith("{"):
                    raise _NotRead(f"`{value}` for a row of an array")
                self.array(f"{place}[{index}]", element, bounds[1:], self.listed(value[1:-1]), row=True)
            else:
                self.build(f"{place}[{index}]", element, value)
        if a_class and len(bounds) > 1:
            raise _NotRead(f"an array of arrays of {kind}")
        if a_class and bounds[0].strip() != str(len(values)):
            self.rest(place, kind, len(values), bounds[0])

    def rest(self, place: str, kind: str, first: int, many: str) -> None:
        """The elements a list says nothing of, built from nothing."""

        at = f"__at_{len(self.lines)}"
        self.lines.append(
            f"for (unsigned long {at} = {first}; {at} < (unsigned long)({many}); ++{at})"
            f" {{ new ((void *)&{place}[{at}]) {kind}(); }}"
        )
        self.watched = self.watched or self.unit.seen_by_the_program(kind)

    def by_default(
        self, kind: str, name: str, place: str, element: str,
        bounds: "list[str]", inside: str, level: str, members,
    ) -> None:
        """A member no value reaches, whose class gives it one."""

        found = re.search(
            rf"(?<![\w.>:]){re.escape(name)}\s*(?:\[[^\]]*\]\s*)*(=(?!=)|\{{)", level
        )
        if found is None:
            raise _NotRead(f"{kind}::{name}'s own value")
        blanked = self.front._without_literals(inside)
        if found.group(1) == "{":
            value = inside[found.start(1): self.front._matching(blanked, found.start(1))]
        else:
            end = found.end(1)
            depth = 0
            while end < len(blanked) and not (depth == 0 and blanked[end] in ",;"):
                depth += (blanked[end] in "([{") - (blanked[end] in ")]}")
                end += 1
            value = inside[found.end(1): end].strip()
        words = set(re.findall(r"[A-Za-z_]\w*", self.front._without_literals(value)))
        if words & ({one for one, _held in members} | {"this"}):
            raise _NotRead(f"{kind}::{name}, whose own value reads another member")
        before, self.within = self.within, self.unit.body(kind)[0]
        try:
            if bounds:
                listed = self.listed(value[1:-1]) if value.startswith("{") else [value]
                self.array(place, element, bounds, listed)
            else:
                self.build(place, element, value)
        finally:
            self.within = before

    # -- the function itself -------------------------------------------------

    def answering(self, name: str) -> "tuple[str, str]":
        """The function where it answers the object, and the call to it."""

        if self.steps:
            raise _NotRead("a value worked out after an object is built")
        kind = self.made
        return (
            f"static {kind} {name}({', '.join(self.parameters)}) {{ {kind} py2bin_made_here; "
            f"{self.front._FILLED_MARK}(py2bin_made_here); {' '.join(self.lines)} "
            f"{cpp_parts.finished(self.root)} return py2bin_made_here; }}",
            f"{name}({', '.join(self.handed)})",
        )

    def written(self, name: str, many: "str | None", room: "str | None") -> "tuple[str, str]":
        """The function, or its steps, and the call that stands for the `new`."""

        self.step()
        kind = self.made
        if many is not None and len(self.steps) > 1 and _DOES_SOMETHING.search(
            self.front._without_literals(many)
        ):
            raise _NotRead(f"`{many}`, read again after an element is built")
        functions = []
        call = ""
        for number, (parameters, handed, lines) in enumerate(self.steps):
            called = f"{name}_{number}" if number else name
            takes, gives = list(parameters), list(handed)
            if many is not None:
                takes.insert(0, "unsigned long __many")
                gives.insert(0, many)
            if number:
                takes.insert(0, f"{kind} *py2bin_made_here")
                gives.insert(0, call)
                opening = "".join(
                    f"{cpp_parts.part(place, one)} "
                    for place, one in self.parts[: self.before[number]]
                )
            else:
                size = f"sizeof({kind})"
                if many is not None:
                    size = f"__many * {size}"
                if room is not None:
                    takes.insert(0, "void *__room")
                    gives.insert(0, room)
                    storage = f"unsigned char *__block = (unsigned char *)__room; "
                elif many is not None and kind in self.unit.heads:
                    # The count in front, which is where `delete[]` reads how
                    # many destructors to run.
                    cookie = self.front._ARRAY_COOKIE
                    storage = (
                        f"unsigned char *__block = (unsigned char *)malloc({cookie} + {size}); "
                        f"if (__block == 0) {{ return 0; }} "
                        f"*(unsigned long *)__block = __many; __block = __block + {cookie}; "
                    )
                else:
                    storage = (
                        f"unsigned char *__block = (unsigned char *)malloc({size}); "
                        f"if (__block == 0) {{ return 0; }} "
                    )
                opening = (
                    f"{storage}for (unsigned long __at = 0; __at < {size}; ++__at) "
                    f"{{ __block[__at] = 0; }} {kind} *py2bin_made_here = ({kind} *)__block; "
                )
            if room is None:
                back = 0
                if many is not None and kind in self.unit.heads:
                    back = self.front._ARRAY_COOKIE
                opening += cpp_parts.block_of(self.root, back) + " "
            functions.append(
                f"static {kind} *{called}({', '.join(takes)}) {{ {opening}"
                + " ".join(lines)
                + f" {cpp_parts.finished(self.root)} return py2bin_made_here; }}"
            )
            call = f"{called}({', '.join(gives)})"
        return "\n".join(functions), call


def _top_level_start(bare: str, at: int) -> int:
    """Where the file-scope declaration that holds `at` begins."""

    depth = start = 0
    line = 0
    for index in range(at):
        one = bare[index]
        if one in "{(":
            depth += 1
        elif one in "})":
            depth -= 1
            if one == "}" and depth == 0:
                start = index + 1
        elif one == ";" and depth == 0:
            start = index + 1
        elif one == "\n":
            if depth == 0 and bare[line:index].lstrip().startswith("#") and bare[index - 1] != "\\":
                start = index + 1
            line = index + 1
    return start


def _asked_for(unit: _Unit, done: int):
    """The next `new` to be written out, from `done` on.

    As its span, the type, how many of it, the room it is given and the value
    - None for `new T()`, which is an object built from nothing.
    """

    front, text, bare = unit.front, unit.text, unit.bare
    found = []
    for one in _MADE.finditer(bare, done):
        kind = " ".join(one.group(1).split()).replace(" *", "*").replace("*", " *", 1)
        opened = one.end() - 1
        many = None
        if one.group(2) == "[":
            shut = _bracket_after(bare, opened)
            follows = re.compile(r"\s*([{(])").match(bare, shut) if shut > 0 else None
            many = text[opened + 1: shut - 1].strip() if shut > 0 else ""
            if follows is None or not many:
                continue
            opened = follows.end() - 1
        found.append((one.start(), kind, many, None, opened))
        break
    for one in _PLACED.finditer(bare, done):
        shut = front._closing_paren(bare, one.end() - 1)
        named = _PLACED_KIND.match(bare, shut + 1) if shut > 0 else None
        if named is not None:
            found.append((
                one.start(), " ".join(named.group(1).split()), None,
                text[one.end(): shut].strip(), named.end() - 1,
            ))
            break
    if not found:
        return None
    start, kind, many, room, opened = min(found)
    if bare[opened] == "(":
        end = front._closing_paren(bare, opened) + 1
    else:
        end = front._matching(bare, opened)
    return start, end, kind, many, room, opened


def _named(kind: str) -> str:
    return re.sub(r"\W+", "_", kind.replace("*", "p"))


def _bracket_after(bare: str, opened: int) -> int:
    depth = 0
    for index in range(opened, len(bare)):
        depth += (bare[index] == "[") - (bare[index] == "]")
        if depth == 0:
            return index + 1
    return -1


def _handing_over(front, unit: "_Unit") -> str:
    """The text, with what hands an object over defined for each class used."""

    kinds = set(re.findall(rf"(?<!\w){front._TAKEN}__(\w+)\s*\(", unit.bare))
    return front._with_the_hand_over(unit.text, sorted(kinds)) if kinds else unit.text


def write_out(front, text: str, filename: str) -> str:
    """Every `new` with a list, and every `new T()` a zero is owed to."""

    if "new" not in text:
        return text
    unit = _Unit(front, text)
    written: "dict[str, str]" = {}
    done = 0
    for _round in range(_ROUNDS):
        asked = _asked_for(unit, done)
        if asked is None:
            return _handing_over(front, unit)
        start, end, kind, many, room, opened = asked
        text, inside = unit.text, unit.text[opened + 1: end - 1].strip()
        braced = text[opened] == "{"
        done = opened + 1
        try:
            settled, a_class = unit.settled(kind)
        except _NotRead:
            if not braced:
                continue
            raise _refused(front, unit, filename, start, kind, many, inside, "its type")
        if a_class and many is None:
            takes_arguments = unit.constructed(settled)
            listed = front._takes_push_back(text, settled) or front._takes_insert(text, settled)
            if not braced:
                if inside or takes_arguments or settled in front._classes_shipped():
                    continue
            elif takes_arguments and not (listed and inside):
                # The braces are the constructor's arguments, and the
                # parentheses are how everything after this reads them.
                unit = _Unit(front, f"{text[:opened]}({inside}){text[end:]}")
                continue
        elif not braced and many is not None and inside:
            continue
        maker = _Maker(unit, start, settled if a_class else kind)
        try:
            if many is not None:
                maker.array(
                    maker.root, maker.made,
                    [many if many.isdigit() else "__many"], maker.listed(inside),
                )
            elif braced:
                maker.build(f"(*{maker.root})", maker.made, "{" + inside + "}")
            else:
                maker.build(f"(*{maker.root})", maker.made, inside or None)
            # Named as every allocation of the class is, which is what says
            # where one is stored that it is a pointer to this class.
            name = f"{_named(maker.made)}__new__0made_{len(written) + 1}"
            made, call = maker.written(name, many, room)
        except _NotRead as why:
            if not braced:
                # Built the way it was before this was asked.
                continue
            raise _refused(
                front, unit, filename, start, kind, many, inside, str(why)
            ) from None
        shape = made.replace(name, "@")
        if shape in written:
            call = call.replace(name, written[shape])
            unit = _Unit(front, text[:start] + call + text[end:])
            done = start
            continue
        written[shape] = name
        reads = set(re.findall(r"[A-Za-z_]\w*", front._without_literals(made)))
        after = [unit.after(one) for one in reads & set(unit.heads)]
        where = max(after) if after else _top_level_start(unit.bare, start)
        text = text[:start] + call + text[end:]
        if where > start:
            where += len(call) - (end - start)
            done = start
        else:
            done = start + len(made) + 2
        unit = _Unit(front, f"{text[:where]}\n{made}\n{text[where:]}")
    return _handing_over(front, unit)


#: `Box x{` and `Box x = {`, the declaration of one object from a list.
_DECLARED = re.compile(r"(?<![.\w>])([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*(=\s*)?\{")

#: `Box xs[3] = {`, whose elements are each built where they stand.
_SEVERAL = re.compile(
    r"(?<![.\w>])([A-Za-z_]\w*)\s+[A-Za-z_]\w*\s*\[\s*(\d*)\s*\]\s*(=\s*)?\{"
)

#: Where the array is, in the call that fills it. The pass that declares an
#: array of objects writes the array's own name there.
HERE = "__py2bin_here"

#: `Box{`, an object with no name.
_UNNAMED = re.compile(r"(?<![.\w>:])([A-Za-z_]\w*)\s*\{")


def left_for_later(front, text: str, name: str, inside: str) -> bool:
    """Whether `name x{inside};` is for `objects_from_lists` to write.

    A list inside the list, or a member with a value of its own that the list
    may say nothing of, and more to build than C's initialiser does. Asked before the templates are written out, where a member may
    not be readable yet; what cannot be told is left to whoever asks.
    """

    unit = _Unit(front, text)
    if name not in unit.heads or not unit.aggregate(name):
        return False
    if "{" not in front._without_literals(inside) and not unit.gives_values(name):
        return False
    return unit.built_by_running(name)


def objects_from_lists(front, text: str) -> str:
    """`Box x{{T(1), 2}, 3};` and `f(Pair{T(1), 2})` as calls answering one.

    The function builds the object where its caller keeps it, so what is made
    and what is taken apart is what C++ makes. Only where C's initialiser
    does not do, and only a list that is read in full: any other is left as
    it stood.
    """

    unit = _arrays_from_lists(front, _Unit(front, _plain_lists_given(front, text)))
    counted = 0
    done = 0
    for _round in range(_ROUNDS):
        found = _next_list(unit, done)
        if found is None:
            break
        start, opened, kind, declared = found
        done = opened + 1
        text = unit.text
        end = front._matching(unit.bare, opened)
        maker = _Maker(unit, start, kind, answered=True)
        name = f"__py2bin_listed_{counted + 1}"
        try:
            maker.build(maker.root, kind, text[opened:end])
            made, call = maker.answering(name)
        except _NotRead:
            continue
        counted += 1
        reads = set(re.findall(r"[A-Za-z_]\w*", front._without_literals(made)))
        where = max(unit.after(one) for one in reads & set(unit.heads))
        if where > start:
            # Its class is defined below what makes one of it: a method of
            # the class itself, whose body is written out after it.
            where += len(call) - (end - start)
        text = text[:start] + (f"= {call}" if declared else call) + text[end:]
        if where > start:
            where += 2 if declared else 0
        else:
            done = start + len(made) + 2
        unit = _Unit(front, f"{text[:where]}\n{made}\n{text[where:]}")
    return _handing_over(front, unit)


def _plain_lists_given(front, text: str) -> str:
    """`Deep d{{{1, 2}, {3, 4}}, 5};` with the `=` C has there.

    The pass that writes it reads a list in a list and no further down.
    """

    unit = _Unit(front, text)
    edits = []
    for found in _DECLARED.finditer(unit.bare):
        if (
            found.group(1) in unit.heads and not found.group(3)
            and front._could_start_a_declaration(unit.bare, found.start())
            and unit.aggregate(found.group(1))
            and not unit.built_by_running(found.group(1))
        ):
            opened = found.end() - 1
            inside = unit.bare[opened: front._matching(unit.bare, opened)]
            level = deepest = 0
            for one in inside:
                level += (one == "{") - (one == "}")
                deepest = max(deepest, level)
            if deepest > 2:
                edits.append(opened)
    for opened in reversed(edits):
        text = f"{text[:opened]}= {text[opened:]}"
    return text


def _arrays_from_lists(front, unit: _Unit) -> _Unit:
    """`Box xs[3] = {{T(1), 2}, {T(3), 4}};` filled by one call."""

    done = counted = 0
    throws = front._THROWS.search(unit.bare) is not None
    for _round in range(_ROUNDS):
        found = _SEVERAL.search(unit.bare, done)
        if found is None:
            return unit
        done = found.end()
        kind, opened = found.group(1), found.end() - 1
        text, bare = unit.text, unit.bare
        if (
            kind not in unit.heads
            or front._depth_at(bare, opened) == 0
            or not front._could_start_a_declaration(bare, found.start())
            or opened in front._member_level_braces(bare)
            # One filled on the first call only is not this.
            or re.search(r"(?<!\w)static\s+(?:const\s+)?$", bare[: found.start()][-40:])
            or unit.aggregate(kind) and not unit.built_by_running(kind)
            # One with a constructor has its elements built one to a statement
            # already, which does where none of them can leave by throwing.
            or not unit.aggregate(kind) and not (
                throws and unit.constructed(kind) and kind not in front._classes_shipped()
            )
        ):
            continue
        end = front._matching(bare, opened)
        maker = _Maker(unit, found.start(), kind)
        values = maker.listed(text[opened + 1: end - 1])
        many = found.group(2) or str(len(values))
        if not values or int(many) < len(values):
            continue
        name = f"__py2bin_filled_{counted + 1}"
        try:
            maker.array(maker.root, kind, [many], values)
            made, call = maker.written(name, many, HERE)
        except _NotRead:
            continue
        counted += 1
        start = found.start(2)
        call = f"{many}] = {{{call}}}"
        where = max(
            unit.after(one)
            for one in set(re.findall(r"[A-Za-z_]\w*", front._without_literals(made)))
            & set(unit.heads)
        )
        if where > start:
            where += len(call) - (end - start)
        text = text[:start] + call + text[end:]
        if where <= start:
            done += len(made) + 2
        unit = _Unit(front, f"{text[:where]}\n{made}\n{text[where:]}")
    return unit


def _next_list(unit: _Unit, done: int):
    """The next list to write out: where it starts, its brace and its class."""

    front, bare = unit.front, unit.bare
    asked: "dict[str, bool]" = {}

    def wanted(kind: str, opened: int) -> bool:
        if kind not in unit.heads or kind in front._classes_shipped():
            return False
        if kind not in asked:
            asked[kind] = unit.aggregate(kind) and unit.built_by_running(kind)
        if not asked[kind]:
            return False
        inside = bare[opened + 1: front._matching(bare, opened) - 1]
        if ";" in inside:
            # What makes a closure stands in it still, and goes ahead of the
            # statement: the pass that reads these has not been.
            return False
        if unit.gives_values(kind):
            # C's initialiser makes a zero of what the list says nothing of.
            return True
        return bool(inside.strip()) and (
            "{" in inside or unit.seen_by_the_program(kind)
        )

    for one in _UNNAMED.finditer(bare, done):
        opened = one.end() - 1
        word = one.group(1)
        if word in unit.heads:
            before = bare[: one.start()].rstrip()
            last = re.search(r"[A-Za-z_]\w*$", before[-40:])
            if (
                last.group(0) != "return" if last is not None
                else before.endswith("->")
                or not before.endswith(front._OPENS_A_VALUE + front._AN_OPERATOR_ENDS)
            ):
                continue
            if wanted(word, opened):
                return one.start(), opened, word, False
            continue
        named = _DECLARED.search(bare, max(0, bare.rfind("\n", 0, one.start())), opened + 1)
        while named is not None and named.end() - 1 != opened:
            named = _DECLARED.search(bare, named.start() + 1, opened + 1)
        if named is None or named.group(1) not in unit.heads:
            continue
        if (
            front._depth_at(bare, opened) > 0
            and front._could_start_a_declaration(bare, named.start())
            and re.compile(r"\s*;").match(bare, front._matching(bare, opened))
            and opened not in front._member_level_braces(bare)
            and wanted(named.group(1), opened)
        ):
            return named.end(2), opened, named.group(1), True
    return None


def _refused(front, unit, filename, start, kind, many, inside, why):
    bounds = f"[{many}]" if many is not None else ""
    return front.CppTranslationError(
        filename, front._line_of(unit.text, start),
        f"`new {kind}{bounds}{{{' '.join(inside.split())}}}` is given {why}; py2bin "
        f"builds each member of a list where it stands and does not read this "
        f"one. Give {kind} a constructor taking these and write `new {kind}(...)`",
    )
