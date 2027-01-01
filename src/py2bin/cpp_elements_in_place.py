"""An object of a struct made from braces where it is wanted, and only there.

    struct Res { int n; ~Res(); };      struct Pair { Res r; int tag; };
    Pair p = {Res{3}, 6};               Pair p = {{3}, 6};
    return Res{4};                      return __py2bin_made_Res_0(4);

C++ makes `p.r` itself from that `Res{3}`, and what is returned from that
`Res{4}`: there is no second object. C copies the one written, and the one
written is then destroyed as well as the copy is. An element of a list is
written as its braces alone, which means the same and is C. Anywhere else the
object is what a function answers, which is made in the room it is wanted in.

Of a class with a constructor, `Buf{4}` is written `Buf(4)`: built in place.
"""

from __future__ import annotations

from . import patterns as re
from .cpp_aggregates import _KIND, _answers, _pieces

_OWNERS = ("unique_ptr", "thread", "unique_lock", "lock_guard", "atomic", "mutex", "future", "promise")


class _Structs:
    """What each struct the program writes is made of."""

    def __init__(self, F, text: str):
        self.F = F
        #: Of each with no constructor, in order: a member's class (or "" for
        #: a pointer or a reference), how many arrays deep, its type as it is
        #: written, its name, and whether it has a value of its own.
        self.plain: "dict[str, list[tuple[str, int, str, str, bool]]]" = {}
        #: The names its template takes.
        self.takes: "dict[str, list[str]]" = {}
        #: Those with something to destroy.
        self.ending: "set[str]" = set()
        #: Those a constructor builds: of a list as such, only one
        #: whose lists `cpp_from_lists` has written out.
        self.built: "set[str]" = set()
        #: Those written where a function can stand after them.
        self.outside: "set[str]" = set()
        self.read(text)

    def read(self, text: str) -> None:
        F = self.F
        shipped = F._classes_shipped()
        bare = F._without_literals(text)
        seen: "set[str]" = set()
        for head in F._CLASS_HEAD.finditer(bare):
            name = head.group(2)
            if name in shipped or name.startswith("__"):
                continue
            ends = F._matching(bare, head.end() - 1) - 1
            inside = bare[head.end(): ends]
            pattern = re.search(r"\btemplate\s*<([^{};]*)>\s*$", bare[: head.start()][-300:])
            level = re.sub(r"~\s+", "~", inside)
            constructed = re.search(rf"(?<![\w~]){name}\s*\(", level) is not None
            if name in seen:
                for known in (self.built, self.ending, self.outside):
                    known.discard(name)
                self.plain.pop(name, None)
                continue
            seen.add(name)
            if re.search(r"~\s*\w", inside):
                self.ending.add(name)
            if ":" in head.group(0).replace("::", "") or re.search(r"\bvirtual\b", inside) or constructed:
                if constructed and pattern is None and (
                    "initializer_list" not in inside or "__py2bin_as_a_list" in inside
                ):
                    self.built.add(name)
                continue
            members = self.members(text, bare, head.end(), ends)
            if not members:
                continue
            self.plain[name] = members
            if pattern is not None:
                self.takes[name] = [
                    one.strip().split()[-1] for one in F._split_arguments(pattern.group(1)) if one.strip()
                ]
            elif re.compile(r"\s*;").match(bare, ends + 1) and self.at_the_top(bare, head.start(), F):
                self.outside.add(name)
        # And one holding one of those is taken apart as it is.
        while True:
            more = {
                name for name, held in self.plain.items()
                if name not in self.ending and any(one[0] in self.ending for one in held)
            }
            if not more:
                return
            self.ending |= more

    def at_the_top(self, bare: str, at: int, F) -> bool:
        """In no function: in nothing, in a namespace, or in a class that is
        no template, where what makes one is a `static` of that class."""

        while True:
            at = self.F._enclosing_brace(bare, at)
            if at < 0:
                return True
            before = bare[max(0, at - 200): at]
            if re.search(r"\bnamespace\b[\w\s:]*$|\bextern\s*$", before):
                continue
            head = next((one for one in F._CLASS_HEAD.finditer(bare) if one.end() - 1 == at), None)
            if head is None or re.search(
                r"\btemplate\s*<[^{};]*>\s*$", bare[: head.start()][-300:]
            ):
                return False

    def members(self, text: str, bare: str, start: int, end: int):
        F = self.F
        found = []
        pieces = _pieces(F, text, bare, start, end)
        for called, begins, stops in pieces or ():
            if called:
                continue
            piece = re.sub(
                r"\b(?:private|protected|public)\s*:", lambda one: " " * len(one.group()),
                bare[begins:stops],
            )
            if re.match(r"\s*(?:using|typedef|friend|static)\b", piece):
                continue
            kind = _KIND.match(piece)
            if kind is None or re.match(r"\s*(?:enum|union|struct\s+\w+\s*\{)", piece):
                return None
            spelled = kind.group(1).strip()
            held = re.sub(r"\b(?:const|struct)\b", " ", spelled).strip()
            for one in F._split_arguments(piece[kind.end():]):
                said = re.match(
                    r"\s*((?:\*\s*(?:const\b\s*)?)*&?)\s*([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)(.*)", one, re.S
                )
                if said is None:
                    return None
                found.append((
                    "" if said.group(1) else held, said.group(3).count("["),
                    f"{spelled} {said.group(1)}".strip(), said.group(2), bool(said.group(4).strip()),
                ))
        return found

    def of(self, kind: str):
        """The members of a type as it is written: `Two<Res>` holds two of them."""

        shaped = re.fullmatch(r"([A-Za-z_]\w*)\s*<(.*)>", kind.strip(), re.S)
        if shaped is None:
            return None if kind in self.takes else self.plain.get(kind)
        takes = self.takes.get(shaped.group(1))
        given = [one.strip() for one in _apart(shaped.group(2))]
        if takes is None or len(given) != len(takes):
            return None
        means = dict(zip(takes, given))

        def filled(spelled: str) -> str:
            return re.sub(r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()), spelled)

        return [
            ("" if "*" in filled(held) or "&" in filled(held) else filled(held), deep, filled(spelled), *rest)
            for held, deep, spelled, *rest in self.plain[shaped.group(1)]
        ]

    def ends(self, kind: str) -> bool:
        """Whether there is something to destroy in one."""

        return kind in self.ending or any(
            one[0] and one[0] != kind and (one[0] in self.ending or "<" in one[0] and self.ends(one[0]))
            for one in ("<" in kind and self.of(kind) or ())
        )


def _apart(written: str) -> "list[str]":
    """Template arguments: at the commas that no angle bracket holds."""

    found, depth, since = [], 0, 0
    for index, one in enumerate(written):
        depth += (one in "<([") - (one in ">)]")
        if one == "," and not depth:
            found.append(written[since:index])
            since = index + 1
    return [*found, written[since:]]


def in_place(text: str, F) -> str:
    if "~" not in text or not re.search(r"[\w>]\s*[{]", text):
        return text
    structs = _Structs(F, text)
    if not structs.ending and not structs.built:
        return text
    text = _declared_as_what_it_is(text, structs, F)
    text = _elements(text, structs, F)
    text = _constructed(text, structs, F)
    text = _returned_lists(text, structs, F)
    return _answered(text, structs, F)


def _returned_lists(text: str, structs: _Structs, F) -> str:
    """`return {4};` with the name of what the function answers."""

    bare = F._without_literals(text)
    # And what a parameter is where nothing is given for it: `Res r = {5}`.
    kinds = sorted(structs.outside & structs.ending & set(structs.plain), key=len, reverse=True)
    for given in reversed(list(re.finditer(
        rf"[(,]\s*(?:const\s+)?({'|'.join(kinds)})\s*&?\s*[A-Za-z_]\w*\s*=\s*(?=\{{)", bare
    ))) if kinds else ():
        text = f"{text[: given.end()]}{given.group(1)}{text[given.end():]}"
    bare = F._without_literals(text)
    for back in reversed(list(re.finditer(r"\breturn\s*(?=\{)", bare))):
        kind = _answers(F, bare, back.start())
        if kind in structs.ending and kind in structs.plain and kind not in structs.takes:
            text = f"{text[: back.start()]}return {kind}{text[back.end():]}"
    return text


def _declared_as_what_it_is(text: str, structs: _Structs, F) -> str:
    """`Res a = Res{4};` and `const auto a = Buf(4);`: what they declare."""

    kinds = sorted((structs.built | set(structs.plain)) - set(structs.takes), key=len, reverse=True)
    if not kinds:
        return text
    pattern = re.compile(
        rf"(?<=[;{{}}(])(\s*(?:const\s+)?)(auto|[A-Za-z_][\w:]*)(\s+[A-Za-z_]\w*)\s*=\s*((?:[A-Za-z_]\w*\s*::\s*)*({'|'.join(kinds)}))\s*([{{(])"
    )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = pattern.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if found.group(2) != "auto" and found.group(2).split("::")[-1] != found.group(5):
            continue
        opens = found.start(6)
        shut = (F._matching(bare, opens) if found.group(6) == "{" else F._closing_paren(bare, opens) + 1)
        if shut <= opens or not re.compile(r"\s*;").match(bare, shut):
            continue
        kind = found.group(4)
        if found.group(6) == "(":
            if "const" in found.group(1) and text[opens + 1: shut - 1].strip():
                written = f"{found.group(1)}{kind}{found.group(3)}{text[opens:shut]}"
            elif found.group(2) == "auto":
                written = f"{found.group(1)}{kind}{found.group(3)} = {text[found.start(4): shut]}"
            else:
                continue
        else:
            written = f"{found.group(1)}{kind}{found.group(3)}{text[opens:shut]}"
        text = f"{text[: found.start()]}{written}{text[shut:]}"
        at = found.start() + 1


def _elements(text: str, structs: _Structs, F) -> str:
    """Every list a struct is made from."""

    if not structs.plain:
        return text
    named = "|".join(re.escape(one) for one in sorted(structs.plain, key=len, reverse=True))
    opens = re.compile(
        rf"(?<![\w.>~])((?:{named})(?:\s*<[^;{{}}()]*>)?)\s*"
        r"(?:(?<=[\s>])[A-Za-z_]\w*\s*((?:\[[^\]]*\]\s*)*)=?\s*)?(\{)"
    )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = opens.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if re.search(r"\b(?:struct|class|union|enum|namespace)\s*$", bare[max(0, found.start() - 40): found.start()]):
            continue
        if ";" in bare[found.end(): F._matching(bare, found.start(3))]:
            continue
        kind = re.sub(r"\s+(?=<)", "", found.group(1).strip())
        if structs.of(kind) is None:
            continue
        text = _list_in_place(text, found.start(3), kind, (found.group(2) or "").count("["), structs, F)


def _list_in_place(text: str, opens: int, kind: str, deep: int, structs: _Structs, F) -> str:
    """The list at `opens` for a `kind`, or `deep` arrays of them, each element
    that names its own type written as its braces alone."""

    bare = F._without_literals(text)
    shut = F._matching(bare, opens) - 1
    members = [] if deep else structs.of(kind) or []
    places, begin = [], opens + 1
    for one in F._split_arguments(bare[opens + 1: shut]):
        places.append(begin)
        begin += len(one) + 1
    #: The last of them that a call makes, where one can throw.
    apart = max((
        index for index, begin in enumerate(places)
        if re.match(r"\s*(?!sizeof\b)[A-Za-z_][\w.:>-]*\s*\(", bare[begin:])
        and re.match(rf"\s*(?:{'|'.join(structs.built) or '(?!)'}|__py2bin_\w+)\s*\(", bare[begin:]) is None
    ), default=-1) if re.search(r"\bthrow\b", bare) else -1
    # Last first, so that what is in front stays where it is.
    for index, begin in reversed(list(enumerate(places))):
        if deep:
            held, below = kind, deep - 1
        elif index < len(members):
            held, below = members[index][0], members[index][1]
        else:
            continue
        held = re.sub(r"\s+(?=<)", "", held)
        if structs.of(held) is None and (held not in structs.built or below):
            continue
        value = re.compile(rf"\s*({re.escape(held)}\s*)?(\{{)").match(bare, begin)
        if value is None or below and value.group(1):
            continue
        ends = F._matching(bare, value.start(2))
        if not re.compile(r"\s*[,}]").match(bare, ends):
            continue
        if held in structs.built:
            inside = text[value.end(): ends - 1]
            if inside.strip() and "{" not in inside:
                start = value.start(1) if value.group(1) else value.start(2)
                text = f"{text[:start]}{held}({inside}){text[ends:]}"
            continue
        text = _list_in_place(text, value.start(2), held, below, structs, F)
        if index < apart and structs.ends(held):
            raise F.CppTranslationError(
                "<c++>", F._line_of(text, opens),
                f"a {held} is made here in a list, and a value after it is a call that can "
                f"throw; py2bin does not take the {held} apart where that call throws. Make "
                "what the call answers first, under a name of its own",
            )
        if value.group(1) and structs.ends(held):
            text = text[: value.start(1)] + text[value.start(2):]
    return text


def _an_expression(bare: str, at: int, after: int, F) -> bool:
    """Whether `Res{...}` between those two is a value: not a class's body, a
    base being begun, what a function answers, or what `new` makes."""

    before = bare[max(0, at - 200): at].rstrip()
    if re.search(r"(?:\b(?:struct|class|union|enum|namespace|new)|->|(?<!:)[:;}]|\w::)$", before):
        # After a `:` it may be the second arm of a choice.
        if not before.endswith(":") or before.endswith("::") or not re.search(r"\?[^;{}]*:$", before):
            return False
    if re.search(r"[\w\])>]$", before) and not re.search(r"\b(?:return|throw|else|case)$|[^-]>$", before):
        return False
    if re.compile(r"\s*\{").match(bare, after):
        return False
    if before.endswith(","):
        depth = 0
        for index in range(at - 1, -1, -1):
            one = bare[index]
            depth += (one in ")]}") - (one in "([{")
            if depth < 0:
                return one != "{" or re.search(r"[\w=,({>]\s*$", bare[:index]) is not None
            if one == ";" and not depth:
                return False
    return not before.endswith("{") or re.search(r"[\w=,({>\]]\s*\{$", before) is not None


def _constructed(text: str, structs: _Structs, F) -> str:
    """`Buf{4}` as `Buf(4)`, of a class whose constructor takes it."""

    kinds = sorted(structs.built & structs.ending, key=len, reverse=True)
    if not kinds:
        return text
    pattern = re.compile(rf"(?<![\w.>~])({'|'.join(kinds)})\s*(\{{)")
    at = 0
    while True:
        bare = F._without_literals(text)
        found = pattern.search(bare, at)
        if found is None:
            return text
        at = found.end()
        after = F._matching(bare, found.start(2))
        inside = text[found.end(): after - 1]
        if (
            not inside.strip() or re.search(r"[{;]", bare[found.end(): after - 1])
            or not _an_expression(bare, found.start(), after, F)
        ):
            continue
        text = f"{text[: found.start(2)]}({inside}){text[after:]}"


def _answered(text: str, structs: _Structs, F) -> str:
    """`Res{4}` where a value goes, as what a function answers."""

    kinds = sorted(structs.outside & structs.ending & set(structs.plain), key=len, reverse=True)
    if not kinds:
        return text
    pattern = re.compile(rf"(?<![\w.>~])({'|'.join(kinds)})\s*(\{{)")
    made: "dict[str, list[str]]" = {}
    #: From where they are counted, the text having been read once before.
    first = 1 + max(map(int, re.findall(r"\b__py2bin_made_\w+?_(\d+)\(", text)), default=-1)
    at = 0
    while True:
        bare = F._without_literals(text)
        found = pattern.search(bare, at)
        if found is None:
            break
        at = found.end()
        kind = found.group(1)
        after = F._matching(bare, found.start(2))
        if ";" in bare[found.end(): after] or not _an_expression(bare, found.start(), after, F):
            continue
        leaves: "list[tuple[str, str, str]]" = []
        if not _leaves(kind, "__made", text[found.end(): after - 1], leaves, structs, F):
            continue
        takes = ", ".join(
            f"{spelled} __a{index}" for index, (spelled, _place, value) in enumerate(
                one for one in leaves if one[2]
            )
        )
        given = [one for one in leaves if one[2]]
        said = {place: f"__a{index}" for index, (_spelled, place, _value) in enumerate(given)}
        body = " ".join(f"{place} = {said.get(place, '0')};" for _spelled, place, _value in leaves)
        shape = f"({takes}) {{ {kind} __made; {body} return __made; }}"
        shapes = made.setdefault(kind, [])
        if shape not in shapes:
            shapes.append(shape)
        text = (
            f"{text[: found.start()]}__py2bin_made_{kind}_{first + shapes.index(shape)}"
            f"({', '.join(value for _s, _p, value in given)}){text[after:]}"
        )
    for kind, shapes in made.items():
        bare = F._without_literals(text)
        head = next(one for one in F._CLASS_HEAD.finditer(bare) if one.group(2) == kind)
        ends = bare.index(";", F._matching(bare, head.end() - 1)) + 1
        written = " ".join(
            f"static {kind} __py2bin_made_{kind}_{index}{shape}" for index, shape in enumerate(shapes, first)
        )
        text = f"{text[:ends]} {written}{text[ends:]}"
    return text


def _leaves(kind: str, place: str, inside: str, leaves, structs: _Structs, F) -> bool:
    """Each number, pointer or object of a shipped class in one, and what it is
    given; False where that is not all there is to it."""

    values = [one.strip() for one in F._split_arguments(inside)] if inside.strip() else []
    members = structs.of(kind) or []
    if len(values) > len(members):
        return False
    for index, (held, deep, spelled, name, valued) in enumerate(members):
        value = values[index] if index < len(values) else ""
        if deep or "&" in spelled or valued and not value:
            return False
        if held in structs.plain:
            if value and not value.startswith("{"):
                return False
            if not _leaves(held, f"{place}.{name}", value[1:-1], leaves, structs, F):
                return False
            continue
        word = re.sub(r"\bstd\s*::\s*|<.*", "", held, flags=re.S).strip()
        shipped = F._is_a_shipped_class(word)
        if held in structs.built or held and any(one in held for one in _OWNERS):
            return False
        if value.startswith("{"):
            if shipped:
                return False
            value = value[1:-1].strip()
        if shipped:
            if value:
                leaves.append((f"const {spelled.replace('const ', '')} &", f"{place}.{name}", value))
            continue
        if re.match(r"(?:.*\W)?const$|const\b(?!.*\*)", spelled):
            return False
        leaves.append((spelled, f"{place}.{name}", value))
    return True
