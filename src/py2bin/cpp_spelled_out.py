"""Braces with the type they are of written in front of them.

    void add(int k, vector<int> v);
    s.add(3, {});            s.add(3, vector<int>{});

Used only for a program that was refused as it was written; see
`cpp_second_reading`. A list of values has no type of its own: what it is
handed to says what is built from it, and that is read here from the
declaration, the class, or the container, and written out - all the way in,
since a list inside a list takes its type from the one around it. Where the
type cannot be read the list is left as it stands.
"""

from __future__ import annotations

from . import patterns as re

#: Those whose list is their elements, each of the one type they hold.
_OF_ONE_TYPE = frozenset(
    "vector deque list forward_list set multiset unordered_set unordered_multiset "
    "initializer_list".split()
)
_OF_PAIRS = frozenset("map multimap unordered_map unordered_multimap".split())
_LITERAL = re.compile(r'\s*(?:u8)?"(?:[^"\\]|\\.)*"\s*')
_MOVES = r"(?:const|volatile|struct|class|typename)"


def spelled_out(text: str, F) -> str:
    text = _sizes_in_parentheses(text, F)
    text = _numbers_in_braces(text, F)
    return _Braces(text, F).written()


def _sizes_in_parentheses(text: str, F) -> str:
    """`sizeof ca / sizeof *ca` with what each is the size of in its own."""

    return F._map_code(text, lambda part: re.sub(
        r"\bsizeof\s*((?:\*\s*)*[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[[^\[\]]*\])*)(?!\s*[\w(.])",
        r"sizeof(\1)", part,
    ))


# -- numbers and pointers ------------------------------------------------------

_A_NUMBER = (
    r"(?:(?:const|static|constexpr|register|volatile)\s+)*"
    r"(?:(?:unsigned|signed|long|short)\s+)*"
    r"(?:int|long|short|char|unsigned|signed|double|float|bool|size_t|ptrdiff_t"
    r"|u?int(?:8|16|32|64)_t|wchar_t|char16_t|char32_t)"
)


def _numbers_in_braces(text: str, F) -> str:
    """`int x{0}, y{5};` as `int x = 0, y = 5;`, and `int{}` as `((int)0)`."""

    declares = re.compile(
        rf"(?:(?<=[;{{}}(])|(?<=\A))(\s*)({_A_NUMBER}|(?:const\s+)?[A-Za-z_]\w*(?=\s*\*))(?=[\s*])"
    )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = declares.search(bare, at)
        if found is None:
            break
        at = found.end()
        if found.group(2).split()[-1] in ("return", "new", "delete", "case", "goto", "else", "throw"):
            continue
        # One declarator at a time, to the `;`.
        while True:
            named = re.compile(
                r"\s*((?:\*\s*(?:const\s*)?)*)([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)(=\s*)?"
            ).match(bare, at)
            if named is None:
                break
            ends = named.end()
            if bare[ends: ends + 1] == "{":
                try:
                    shut = F._matching(bare, ends) - 1
                except ValueError:
                    break
                inside = text[ends + 1: shut].strip()
                if named.group(3):
                    if named.group(4) is None:
                        text = f"{text[:ends].rstrip()} = {text[ends:]}"
                        bare = F._without_literals(text)
                        shut = F._matching(bare, bare.index("{", ends - 1)) - 1
                    after = shut + 1
                elif bare[shut + 1:].lstrip()[:1] in (";", ",") and len(F._split_arguments(inside)) < 2:
                    if not named.group(1) and found.group(2).split()[-1] not in F._ARITHMETIC_WORDS and (
                        "_t" not in found.group(2)
                    ):
                        break
                    value = f"= {inside or 0}"
                    text = f"{text[:named.end(3)].rstrip()} {value}{text[shut + 1:]}"
                    bare = F._without_literals(text)
                    after = len(text[:named.end(3)].rstrip()) + 1 + len(value)
                else:
                    break
            else:
                after = ends
            depth = 0
            while after < len(bare):
                if bare[after] in "([{":
                    depth += 1
                elif bare[after] in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif bare[after] in ",;" and depth == 0:
                    break
                after += 1
            if bare[after: after + 1] != ",":
                break
            at = after + 1
    at = 0
    values = re.compile(rf"(?<![\w.>])({_A_NUMBER})\s*(\{{)")
    while True:
        bare = F._without_literals(text)
        found = values.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if re.search(r"(?:->|\bstruct|\benum|\bclass|\bnew|:|\))\s*$", bare[:found.start()]):
            continue
        shut = F._matching(bare, found.start(2)) - 1
        inside = text[found.end(): shut].strip()
        if len(F._split_arguments(inside)) > 1 or ";" in inside:
            continue
        text = f"{text[:found.start()]}(({found.group(1)})({inside or 0})){text[shut + 1:]}"
        at = found.start()


# -- everything else -----------------------------------------------------------


def _type_parts(spelled: str) -> "tuple[str, list[str]]":
    """`map<string, vector<int>>` as its name and what it is given."""

    spelled = " ".join(re.sub(rf"\b{_MOVES}\b|&", " ", spelled).split())
    if not spelled.endswith(">") or "<" not in spelled:
        return spelled, []
    name, _, inside = spelled[:-1].partition("<")
    parts, depth, since = [], 0, 0
    for index, letter in enumerate(inside):
        if letter in "<([{":
            depth += 1
        elif letter in ">)]}":
            depth -= 1
        elif letter == "," and depth == 0:
            parts.append(inside[since: index].strip())
            since = index + 1
    parts.append(inside[since:].strip())
    return name.strip(), parts


def _parameters(written: str) -> "list[str]":
    """What a function takes, parted at the commas no bracket is around."""

    parts, depth, since = [], 0, 0
    for index, letter in enumerate(written):
        if letter in "<([{":
            depth += 1
        elif letter in ")]}" or letter == ">" and written[index - 1: index] not in ("-", "="):
            depth -= 1
        elif letter == "," and depth == 0:
            parts.append(written[since: index])
            since = index + 1
    if written[since:].strip() or parts:
        parts.append(written[since:])
    return parts


class _Class:
    def __init__(self, name, given, members, builds, methods, based):
        self.name = name
        self.given = given  # the names its template takes
        self.members = members
        self.builds = builds  # what each constructor takes
        self.methods = methods
        self.based = based


class _Braces:
    def __init__(self, text: str, F):
        self.text, self.F = text, F
        self.shipped = F._classes_shipped()
        self.classes: "dict[str, _Class]" = {}
        self.aliases = {
            one.group(1): one.group(2).strip()
            for one in re.finditer(r"\busing\s+([A-Za-z_]\w*)\s*=\s*([^;=]+);", text)
        }
        bare = F._without_literals(text)
        for head in F._CLASS_HEAD.finditer(bare):
            if head.group(2) not in self.shipped and not head.group(2).startswith("__"):
                self.read(head, bare)

        self.constructors_given()

    def constructors_given(self) -> None:
        """A struct holding what cannot be built from nothing, with the
        constructor its list of values amounts to."""

        for name in list(self.classes):
            held = self.classes[name]
            if held.builds or held.given or held.based or not held.members:
                continue
            needs = [
                index for index, (kind, _one) in enumerate(held.members)
                if (of := self.classes.get(self.known(kind))) is not None
                and of.builds and not any(self.takes(one, 0) for one in of.builds)
            ]
            if not needs or any(kind.endswith("[]") or "&" in kind for kind, _one in held.members):
                continue
            if any(self.ends_what_it_holds(self.known(kind)) for kind, _one in held.members):
                # Handed to a constructor there would be two of it, and what
                # it holds let go of twice.
                continue
            head = self.F._class_body_of(self.text, name)
            if head is None:
                continue
            inside = self.text[head.end(): self.F._matching(self.text, head.end() - 1) - 1]
            if any(
                re.search(rf"\b{one}\s*(?:=|\{{)", self.F._at_its_own_level(inside)) for _kind, one in held.members
            ):
                continue
            takes, gives = [], []
            for index, (kind, one) in enumerate(held.members):
                plain = kind.endswith("*") or self.number(self.known(kind))
                nothing = "" if index <= needs[-1] else " = 0" if plain else f" = {self.known(kind)}()"
                takes.append(f"{kind} __py2bin_{one}{nothing}")
                gives.append(f"{one}(__py2bin_{one})")
            written = f"{', '.join(takes)}"
            self.text = (
                f"{self.text[:head.end()]} public: {name}({written}) : {', '.join(gives)} {{}} "
                f"{self.text[head.end():]}"
            )
            held.builds.append(written)

    def ends_what_it_holds(self, kind: str, inside_of: "tuple[str, ...]" = ()) -> bool:
        """A class with a destructor, a copy or a move of its own, or holding
        one: each made besides the member itself the program can see."""

        head = self.F._class_body_of(self.text, kind) if kind in self.classes else None
        if head is None:
            return False
        inside = self.text[head.end(): self.F._matching(self.text, head.end() - 1) - 1]
        if kind not in inside_of and any(
            self.ends_what_it_holds(self.known(held.removesuffix("[]")), (*inside_of, kind))
            for held, _one in self.classes[kind].members if not held.endswith("*")
        ):
            return True
        return bool(re.search(rf"~\s*{kind}\b", inside)) or bool(re.search(
            rf"(?<![\w~]){kind}\s*\(\s*(?:const\s+)?{kind}\s*(?:const\s*)?&", inside
        ))

    # -- what is declared ------------------------------------------------------

    def read(self, head, bare: str) -> None:
        F = self.F
        try:
            ends = F._matching(bare, head.end() - 1) - 1
        except ValueError:
            return
        ahead = re.search(
            r"\btemplate\s*<([^;{}]*)>\s*$", bare[max(0, head.start() - 300): head.start()]
        )
        given = [
            re.split(r"\s+", one.partition("=")[0].strip())[-1]
            for one in F._split_arguments(ahead.group(1))
        ] if ahead else []
        inside = bare[head.end(): ends]
        level = F._at_its_own_level(inside)
        members, builds, methods = [], [], {}
        name = head.group(2)
        for made in re.finditer(r"(~?[A-Za-z_]\w*)\s*(\()", level):
            before = level[: made.start()].rstrip()
            shut = F._closing_paren(inside, made.start(2))
            if shut < 0:
                continue
            takes = self.text[head.end() + made.start(2) + 1: head.end() + shut]
            if made.group(1) == name and before[-1:] in ("", ";", "}", ":", "t", "r", ">"):
                if re.search(rf"\b(?:const\s+)?{re.escape(name)}\s*&", takes) is None:
                    builds.append(takes)
            elif re.search(r"[\w>&*]$", before) and not re.search(r"\b(?:return|new|else)$", before):
                methods.setdefault(made.group(1), []).append(takes)
        for one in re.finditer(r"[^;{}]+(?:\{[^{};]*\}|\{\s*\})?\s*;", level):
            piece = re.sub(r"^\s*(?:(?:public|private|protected)\s*:\s*)*", "", one.group())
            piece = re.sub(r"\{\s*\}|=[^,;]*", "", piece)
            if "(" in piece or re.match(r"(?:using|typedef|friend|static|struct|class|enum)\b", piece):
                continue
            read = re.fullmatch(
                r"((?:const\s+)?[A-Za-z_][\w\s]*?(?:<.*>)?(?:\s*\*)*)\s*\b([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)"
                r"\s*((?:\[[^\]]*\]\s*)*);", piece.strip(), re.S,
            )
            if read is None:
                continue
            for word in read.group(2).split(","):
                members.append((read.group(1).strip() + ("[]" if read.group(3).strip() else ""), word.strip()))
        self.classes[name] = _Class(name, given, members, builds, methods, bool((head.group(3) or "").strip()))

    # -- what a list is, given its type ----------------------------------------

    def value(self, kind: str, written: str) -> str:
        """One element or argument, for something of this type."""

        plain = written.strip()
        kind = self.known(kind)
        if plain.startswith("{") and self.F._matching(self.F._without_literals(plain), 0) == len(plain):
            made = self.spell(kind, plain[1:-1].strip())
            return written if made is None else made
        if kind == "string" and _LITERAL.fullmatch(plain):
            return f"string({plain})"
        return written

    def known(self, kind: str) -> str:
        kind = " ".join(re.sub(rf"\b{_MOVES}\b|&", " ", kind).split())
        for _again in range(4):
            if kind not in self.aliases:
                break
            kind = " ".join(re.sub(rf"\b{_MOVES}\b", " ", self.aliases[kind]).split())
        return kind

    def spell(self, kind: str, inside: str, named: bool = False) -> "str | None":
        """`kind` built from what the braces hold, or None where it is not
        known how. `named` where the type is written already."""

        F = self.F
        kind = self.known(kind)
        parts = [one.strip() for one in F._split_arguments(inside)] if inside.strip() else []
        if kind.endswith("*") or all(word in F._ARITHMETIC_WORDS for word in kind.split()) and kind:
            if len(parts) > 1:
                return None
            return f"(({kind})({parts[0] if parts else 0}))"
        name, given = _type_parts(kind)
        if not parts and re.search(rf"\b(?:class|typename)\s+{re.escape(kind)}\b", self.text):
            return f"{kind}()"
        if name == "string":
            if not parts:
                return "string()"
            if len(parts) == 1 and not parts[0].startswith(("'", "{")):
                return f"string({parts[0]})"
            return f"string{{{inside}}}"
        if name in _OF_ONE_TYPE and given:
            if len(parts) == 1 and not parts[0].startswith("{") and self.same(parts[0], kind):
                return f"{kind}({parts[0]})"
            held = self.known(given[0])
            if (
                parts and name in ("vector", "deque", "list")
                and self.no_number(held) and len(parts) <= 2
                and re.fullmatch(r"\d+[uUlL]*", parts[0])
                and not self.from_a_number(held)
            ):
                return f"{kind}({', '.join([parts[0], *(self.value(held, one) for one in parts[1:])])})"
            return f"{kind}{{{', '.join(self.value(held, one) for one in parts)}}}"
        if name in _OF_PAIRS and len(given) >= 2:
            if len(parts) == 1 and not parts[0].startswith("{"):
                return f"{kind}({parts[0]})" if self.same(parts[0], kind) else None
            made = []
            for one in parts:
                if not one.startswith("{"):
                    made.append(one)
                    continue
                both = F._split_arguments(one[1:-1])
                if len(both) != 2:
                    return None
                made.append("{" + ", ".join(
                    side.strip() if _LITERAL.fullmatch(side) else self.value(of, side).strip()
                    for of, side in zip(given, both)
                ) + "}")
            return f"{kind}{{{', '.join(made)}}}"
        if name == "array" and given:
            if len(parts) == 1 and parts[0].startswith("{") and not self.known(given[0]).startswith("array"):
                within = F._split_arguments(parts[0][1:-1])
                if len(within) > 1:
                    parts = within
            return f"{kind}{{{', '.join(self.value(given[0], one).strip() for one in parts)}}}"
        if name == "pair" and len(given) == 2:
            if len(parts) == 2:
                return f"{kind}({self.value(given[0], parts[0]).strip()}, {self.value(given[1], parts[1]).strip()})"
            return f"{kind}()" if not parts else None
        if name == "optional" and given:
            if not parts:
                return f"{kind}()"
            if len(parts) == 1:
                return f"{kind}({self.value(given[0], parts[0]).strip()})"
            return None
        if name in ("shared_ptr", "unique_ptr", "function") and len(parts) <= 1:
            return f"{kind}({inside})"
        return self.of_a_class(kind, name, given, parts)

    def of_a_class(self, kind, name, given, parts) -> "str | None":
        held = self.classes.get(name)
        if held is None:
            return None
        means = dict(zip(held.given, given))

        def filled(spelled: str) -> str:
            return re.sub(r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()), spelled)

        listed = next(
            (
                one for one in held.builds
                if "initializer_list" in one and len(_parameters(one)) == 1
            ),
            None,
        )
        if listed is not None and parts:
            within = re.search(r"initializer_list\s*<(.*)>", listed)
            if within is not None and self.could_be(filled(within.group(1)), parts):
                return f"{kind}{{{', '.join(self.value(filled(within.group(1)), one).strip() for one in parts)}}}"
        if held.builds:
            fits = [one for one in held.builds if self.takes(one, len(parts))]
            if not fits:
                return None
            if len(fits) == 1:
                wanted = [
                    self.parameter(filled(one)) for one in _parameters(fits[0])
                ]
                parts = [self.value(kind_of, one).strip() for kind_of, one in zip(wanted, parts)]
            elif any(one.startswith("{") for one in parts):
                return None
            return f"{kind}({', '.join(parts)})"
        if held.based or len(parts) > len(held.members):
            return None
        return f"{kind}{{" + ", ".join(
            one if kind_of.endswith("[]") else self.value(filled(kind_of), one).strip()
            for (kind_of, _member), one in zip(held.members, parts)
        ) + "}"

    def takes(self, written: str, count: int) -> bool:
        each = [one for one in _parameters(written) if one.strip() not in ("", "void")]
        needed = sum("=" not in one for one in each)
        return needed <= count <= len(each)

    def parameter(self, written: str) -> str:
        """The type a parameter is declared with."""

        written = written.partition("=")[0].strip()
        named = re.fullmatch(r"(.*[\s*&>])[A-Za-z_]\w*", written, re.S)
        if named is not None and re.sub(rf"\b{_MOVES}\b", "", named.group(1)).strip(" &*"):
            return named.group(1).strip()
        return written

    def number(self, kind: str) -> bool:
        return bool(kind) and all(word in self.F._ARITHMETIC_WORDS for word in kind.split())

    def no_number(self, kind: str) -> bool:
        """Whether this is known to be something a number does not become.

        A name nothing here declares is a header's: `uint8_t` is a number,
        and `vector<uint8_t> v{1, 255}` holds the two of them.
        """

        name, given = _type_parts(kind)
        return bool(
            given or kind.endswith("*") or name == "string" or name in self.classes
            or re.search(rf"\benum\s+(?:class\s+|struct\s+)?{re.escape(name)}\b", self.text)
        )

    def from_a_number(self, kind: str) -> bool:
        held = self.classes.get(_type_parts(kind)[0])
        return held is not None and any(self.takes(one, 1) for one in held.builds)

    def same(self, written: str, kind: str) -> bool:
        held = self.kind_of(written, self.at)
        return held is not None and self.known(held).replace(" ", "") == kind.replace(" ", "")

    def could_be(self, kind: str, parts: "list[str]") -> bool:
        """Whether a list's elements are of this type, as far as is said."""

        kind = self.known(kind)
        if self.number(kind):
            return not any(_LITERAL.fullmatch(one) or one.startswith("{") for one in parts)
        if kind == "string":
            return all(
                not re.match(r"[-+]?[\d.']", one) and not one.startswith("{") for one in parts
            )
        return True

    def kind_of(self, written: str, at: int) -> "str | None":
        """The type of a name, a member or an element, as the program spells it."""

        steps = _STEP.findall(written)
        if "".join("".join(one) for one in steps).replace(" ", "") != written.replace(" ", ""):
            return self.F._deduced_type(written, self.text, at)
        kind = None
        for joined, name, subscript in steps:
            if subscript:
                if kind is None:
                    return None
                if kind.endswith("*"):
                    kind = kind[:-1].strip()
                    continue
                holds, given = _type_parts(self.known(kind))
                if not given:
                    return self.F._deduced_type(written, self.text, at)
                kind = given[1] if holds in _OF_PAIRS else given[0]
            elif not joined:
                if name == "this":
                    around = self.class_around(at)
                    kind = None if around is None else around
                else:
                    kind = self.named(name, at)
            else:
                held = self.classes.get(_type_parts(self.known((kind or "").replace("*", "")))[0])
                kind = next(
                    (of for of, one in getattr(held, "members", ()) if one == name), None
                )
            if kind is None:
                return self.F._deduced_type(written, self.text, at)
        return kind

    def class_around(self, at: int) -> "str | None":
        around = [
            head for head in self.F._CLASS_HEAD.finditer(self.text, 0, at)
            if self.F._matching(self.text, head.end() - 1) > at
        ]
        return around[-1].group(2) if around else None

    def named(self, name: str, at: int) -> "str | None":
        since = max(0, at - 20000)
        found = None
        for one in re.compile(
            rf"(?:(?<=[;{{}}(,])|(?<=[;{{}}(,]\s))\s*((?:(?:const|static)\s+)*(?:(?:unsigned|signed|long|short)\s+)*"
            rf"[A-Za-z_]\w*(?:\s*<[^;{{}}()=]*>)?(?:\s*const)?(?:\s*[*&]+|\s))\s*{re.escape(name)}\s*(?=[;=,(){{\[:])"
        ).finditer(self.text, since, at):
            if one.group(1).split()[0] not in (
                "return", "new", "delete", "else", "case", "goto", "throw", "auto", "using"
            ) and one.group(1).split()[-1] != "auto":
                found = one.group(1)
        if found is not None:
            return re.sub(r"\bstatic\b|&", " ", found).strip()
        around = self.classes.get(self.class_around(at) or "")
        return next((of for of, one in getattr(around, "members", ()) if one == name), None)

    # -- where a list stands ---------------------------------------------------

    def written(self) -> str:
        F = self.F
        self.at = 0
        bare = F._without_literals(self.text)
        index = 0
        while True:
            index = bare.find("{", index)
            if index < 0:
                return self.text
            self.at = index
            change = None
            before = bare[:index].rstrip()[-400:]
            if _A_DERIVED_CLASS.search(before) is None and (
                before[-1:] in ("(", ",", "=") or re.search(r"\w$|>$|\]$", before)
            ):
                try:
                    shut = F._matching(bare, index) - 1
                except ValueError:
                    return self.text
                if ";" not in bare[index:shut] or "[" in bare[index:shut]:
                    change = self.change(bare, index, shut)
            if change is None:
                index += 1
                continue
            start, end, made = change
            if self.text[start:end] == made:
                index += 1
                continue
            self.text = f"{self.text[:start]}{made}{self.text[end:]}"
            bare = F._without_literals(self.text)
            index = max(start + len(made), index + 1)

    def change(self, bare: str, index: int, shut: int) -> "tuple[int, int, str] | None":
        F, text = self.F, self.text
        before = bare[:index].rstrip()
        inside = text[index + 1: shut]
        last = before[-1:]
        if last == "=":
            left = before[:-1].rstrip()
            if left[-1:] in "=!<>+-*/%&|^":
                return None
            begins, depth = len(left), 0
            while begins > 0 and not (depth == 0 and left[begins - 1] in ";{}("):
                begins -= 1
                depth += (left[begins] in ")]") - (left[begins] in "([")
            spelled = text[begins: len(left)].strip()
            if left[begins - 1: begins] == "(" and not re.search(r"\bfor\s*$", left[: begins - 1]):
                # What an argument is where none is given.
                taken = _parameters(spelled)[-1]
                read = _A_DECLARATION.fullmatch(taken.strip())
                if read and not inside.strip() and _type_parts(self.known(read.group(1)))[0] in self.classes:
                    return None  # `const Opt &o = {}` is read as it stands
                made = self.spell(read.group(1), inside.strip()) if read else None
                return None if made is None else (index, shut + 1, made)
            read = _A_DECLARATION.fullmatch(spelled)
            if read is not None and read.group(1).split()[0] not in ("return", "using", "else", "case"):
                return self.declared(read, inside, index, shut)
            if not spelled or left[-1] == ",":
                return None
            if not re.match(r"\s*;", bare[shut + 1:]):
                return None
            called = re.fullmatch(r"([A-Za-z_]\w*)\s*(\.|->)\s*([A-Za-z_]\w*)\s*\(\s*\)", spelled)
            held = called and self.answered(called, begins) or self.kind_of(spelled, begins)
            made = self.spell(held, inside.strip()) if held else None
            return None if made is None else (index, shut + 1, made)
        if last in "(,":
            return self.argument(bare, index, shut, inside)
        if re.search(r"(?<!\w)return$", before):
            held = self.answered_here(bare, index)
            made = self.spell(held, inside.strip()) if held else None
            return None if made is None else (index, shut + 1, f" {made}")
        # `T name{...}` and `T{...}`.
        begins = max(before.rfind(one) for one in ";{}(") + 1
        read = _A_DECLARATION.fullmatch(text[begins: len(before)].strip())
        if read is not None and read.group(1).split()[0] not in (
            "return", "using", "else", "case", "new", "class", "struct", "enum", "namespace",
            "union", "throw",
        ):
            return self.declared(read, inside, index, shut)
        new = re.search(r"(?<!\w)new\s+([A-Za-z_]\w*(?:\s*<[^;{}()]*>)?)$", before)
        if new is not None and new.group(1) in self.F._ARITHMETIC_WORDS:
            return None  # `new double{}` is read as it is
        if new is not None:
            made = self.spell(new.group(1), inside.strip())
            return None if made is None else (len(before) - len(new.group(1)), shut + 1, made)
        typed = re.search(r"(?<![\w.>:])([A-Za-z_]\w*(?:<[^;{}()]*>)?)$", before)
        if typed is not None and (
            _type_parts(typed.group(1))[0] in self.classes or "<" in typed.group(1)
            or typed.group(1) == "string" and not inside.strip()
        ) and not re.search(r"\b(?:struct|class|enum|union|namespace|public|private|:)\s*$",
                            before[: typed.start()]):
            made = self.spell(typed.group(1), inside.strip())
            if made is not None and ("{" in inside or made.startswith(f"{typed.group(1)}(")):
                return typed.start(), shut + 1, made
        return None

    def declared(self, read, inside: str, index: int, shut: int):
        """`T name{...}`: what the elements are, the braces themselves kept."""

        kind, name, sizes = read.group(1), read.group(2), read.group(3)
        plain = self.known(re.sub(r"\b(?:static|constexpr|inline)\b", " ", kind))
        if sizes.strip():
            within = [one.strip() for one in re.findall(r"\[([^\[\]]*)\]", sizes)][1:]
            if within:
                return self.rows_declared(plain, inside, within, index, shut)
            made = ", ".join(self.value(plain, one).strip() for one in self.F._split_arguments(inside))
            equals = "" if self.text[:index].rstrip().endswith("=") else "= "
            return index, shut + 1, f"{equals}{{{made}}}"
        if plain == "auto":
            return self.listed_auto(read, inside, index, shut)
        made = self.spell(plain, inside.strip())
        if made is None or made.startswith("(("):
            return None
        kept = made[len(plain):]
        if kept.startswith("("):
            named = self.text[:index].rstrip()
            named = named[:-1].rstrip() if named.endswith("=") else named
            if kept == "()":
                if re.search(rf"\b(?:class|typename)\s+{re.escape(plain)}\b", self.text):
                    # What a template is given may be a number, which `T v{};`
                    # sets to zero and `T v;` leaves as it was.
                    return None
                return len(named), shut + 1, ""
            if plain in ("string",) or _type_parts(plain)[0] == "function":
                return None
            if self.a_member(index):
                # `Trace a{"a"};` in a class: in parentheses it is a method.
                if "{" not in inside:
                    return None
                return len(named), shut + 1, f"{{{kept[1:-1]}}}"
            return len(named), shut + 1, kept
        return index, shut + 1, kept

    def a_member(self, at: int) -> bool:
        """Whether what stands at `at` is written in a class and in no method."""

        code, depth = self.F._without_literals(self.text[:at]), 0
        for index in range(len(code) - 1, -1, -1):
            depth += (code[index] == "}") - (code[index] == "{")
            if depth < 0:
                since = max(code.rfind(one, 0, index) for one in ";{}") + 1
                return re.search(r"\b(?:class|struct)\s+\w[^()]*$", code[since:index]) is not None
        return False

    def rows_declared(self, plain: str, inside: str, within: "list[str]", index: int, shut: int):
        """`T name[2][2] = {...}`: a value in braces is a row and not an element.

        Only for a class built by a constructor. A number, a pointer and a
        plain struct take their values as C has them, braces left out or not.
        """

        F = self.F
        holds = _type_parts(plain)[0]
        head = self.F._class_body_of(self.text, holds)
        if head is not None and not F._has_a_constructor(self.text, head):
            return None
        if head is None and holds not in _OF_ONE_TYPE | _OF_PAIRS | {"string"}:
            return None
        if not all(one.isdigit() for one in within):
            return None
        values = [one.strip() for one in F._split_arguments(inside) if one.strip()]
        rows = F._rows_of_a_list(values, [int(one) for one in within])
        if rows is None:
            return None

        def spelled(row: str, deep: int) -> str:
            if deep == 0:
                return self.value(plain, row).strip()
            parts = [one.strip() for one in F._split_arguments(row[1:-1]) if one.strip()]
            return "{" + ", ".join(spelled(one, deep - 1) for one in parts) + "}"

        made = ", ".join(spelled(one, len(within)) for one in rows)
        equals = "" if self.text[:index].rstrip().endswith("=") else "= "
        return index, shut + 1, f"{equals}{{{made}}}"

    def listed_auto(self, read, inside, index, shut):
        """`auto some = {1, 2, 3};`: as good as a vector of them."""

        parts = [one.strip() for one in self.F._split_arguments(inside)]
        if not parts or "&" in read.group(1) or not self.text[:index].rstrip().endswith("="):
            return None
        kinds = {self.kind_of(one, index) for one in parts}
        if len(kinds) != 1 or None in kinds:
            return None
        kind = self.known(kinds.pop())
        start = self.text.rindex(read.group(1), 0, index)
        named = self.text[start + len(read.group(1)): index].rstrip()[:-1].strip()
        # The elements first, and the list as where they are and how many.
        return start, shut + 1, (
            f"{kind} __py2bin_of_{named}[] = {{{inside}}}; "
            f"initializer_list<{kind}> {named}(__py2bin_of_{named}, {len(parts)})"
        )

    def answered_here(self, bare: str, at: int) -> "str | None":
        """What the function or the lambda around a `return` answers."""

        while True:
            at = self.F._enclosing_brace(bare, at)
            if at < 0:
                return None
            ahead = bare[max(0, at - 600): at].rstrip()
            arrow = re.search(r"->\s*([A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?(?:\s*\*)*)$", ahead)
            if arrow is not None:
                return arrow.group(1)
            ahead = re.sub(r"(?:\s|\b(?:const|noexcept|override|final|mutable)\b)+$", "", ahead)
            if not ahead.endswith(")"):
                if re.search(r"(?:\belse|\bdo|\btry|[;{}])$", ahead) or not ahead:
                    continue
                return None
            depth, index = 0, len(ahead) - 1
            while index >= 0:
                depth += (ahead[index] == ")") - (ahead[index] == "(")
                if depth == 0:
                    break
                index -= 1
            ahead = ahead[:max(index, 0)].rstrip()
            if re.search(r"(?<!\w)(?:if|for|while|switch|catch)$", ahead):
                continue
            named = re.search(
                r"(?:(?<=[;{}>:])|\A|(?<=\s))\s*((?:const\s+)?[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?(?:\s*\*)*)\s+"
                r"(?:[A-Za-z_]\w*(?:\s*<[^;{}()]*>)?\s*::\s*)*(?:operator\s*[^\s\w]+|[A-Za-z_]\w*)$", ahead
            )
            if named is None or named.group(1) in ("return", "new", "else"):
                return None
            return named.group(1)

    def answered(self, called, at: int) -> "str | None":
        """What `h.get()` answers, where one method of that name is written."""

        held = self.kind_of(called.group(1), at)
        head = held and self.F._class_body_of(self.text, _type_parts(self.known(held.replace("*", "")))[0])
        if not head:
            return None
        ends = self.F._matching(self.text, head.end() - 1)
        found = re.findall(
            rf"(?<=[;{{}}:])\s*((?:const\s+)?[A-Za-z_]\w*(?:\s*<[^;{{}}()]*>)?)\s*&\s*{called.group(3)}\s*\(",
            self.text[head.end() - 1: ends],
        )
        return found[0] if len(set(found)) == 1 else None

    def argument(self, bare: str, index: int, shut: int, inside: str):
        depth, at, commas = 0, index - 1, 0
        while at >= 0:
            if bare[at] in ")]}":
                depth += 1
            elif bare[at] in "([{":
                if depth == 0:
                    break
                depth -= 1
            elif bare[at] == "," and depth == 0:
                commas += 1
            elif bare[at] == ";" and depth == 0:
                return None
            at -= 1
        if at < 0 or bare[at] != "(":
            return None
        closing = self.F._closing_paren(bare, at)
        given = self.F._split_arguments(self.text[at + 1: closing])
        ahead = bare[:at].rstrip()
        called = re.search(r"([A-Za-z_]\w*)(\s*<[^;{}()]*>)?$", ahead)
        if called is None:
            return None
        name = called.group(1)
        reached = re.search(
            r"((?:[A-Za-z_]\w*|\bthis)(?:\[[^\[\]]*\])*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*(?:\[[^\[\]]*\])*)*)\s*(?:\.|->)\s*$",
            ahead[: called.start()],
        )
        wanted = None
        if reached is not None:
            wanted = self.of_a_method(reached.group(1), name, commas, len(given), at)
            if wanted == "":
                return self.inserted(bare, reached.group(1), index, shut, inside)
        elif re.search(r"(?:\.|->)\s*$", ahead[: called.start()]):
            return None
        else:
            kind = name + (called.group(2) or "").strip()
            declared = re.search(
                r"(?:(?<=[;{}])|(?<=[;{}]\s))\s*((?:const\s+)?[A-Za-z_]\w*(?:<[^;{}()]*>)?)\s+$",
                ahead[: called.start()],
            )
            if declared is not None and declared.group(1).split()[-1] not in ("return", "else", "new", "throw"):
                # `L b({1, 2});`: what is built is an `L`.
                if len(given) == 1 and any(
                    "initializer_list" in one
                    for one in getattr(self.classes.get(_type_parts(declared.group(1))[0]), "builds", ())
                ):
                    return at, closing + 1, f"{{{inside}}}"
                kind = declared.group(1)
            wanted = self.of_a_call(kind, commas, len(given), at)
        if not wanted:
            return None
        made = self.spell(self.parameter(wanted), inside.strip())
        return None if made is None else (index, shut + 1, made)

    def of_a_call(self, kind: str, which: int, count: int, at: int) -> "str | None":
        name, given = _type_parts(self.known(kind))
        held = self.classes.get(name)
        if held is not None:
            means = dict(zip(held.given, given))
            found = [one for one in held.builds if self.takes(one, count)]
            if len(found) != 1:
                return None
            return re.sub(
                r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()),
                _parameters(found[0])[which],
            )
        takes = []
        for one in re.finditer(
            rf"(?<![\w.>:]){re.escape(name)}\s*(\()|(?<![\w.>]){re.escape(name)}\s*=\s*\[[^\]]*\]\s*(\()", self.text
        ):
            opened = one.start(1) if one.group(1) else one.start(2)
            shut = self.F._closing_paren(self.text, opened)
            if shut < 0:
                continue
            if one.group(1):
                if not re.search(r"[\w>&*]\s*$", self.text[max(0, one.start() - 40): one.start()]) or re.search(
                    r"\b(?:return|else|new|throw|case)\s*$", self.text[max(0, one.start() - 40): one.start()]
                ):
                    continue
                if not re.match(r"\s*(?:const\s*|noexcept\s*)*(?:->[^;{}]*)?[{;]", self.text[shut + 1: shut + 80]):
                    continue
            written = self.text[opened + 1: shut]
            if self.takes(written, count) and '"' not in written:
                takes.append(_parameters(written)[which])
        kinds = {" ".join(self.parameter(one).split()) for one in takes}
        return kinds.pop() if len(kinds) == 1 else None

    def of_a_method(self, receiver, name, which, count, at) -> "str | None":
        """The type a method's argument is; "" for a list of what a container
        holds, handed to its `insert`."""

        if receiver == "this":
            held = self.class_around(at)
        else:
            held = self.kind_of(receiver, at)
        if held is None:
            return None
        kind, given = _type_parts(self.known(held.replace("*", "")))
        user = self.classes.get(kind)
        if user is not None:
            found = [one for one in user.methods.get(name, ()) if self.takes(one, count)]
            if len(found) != 1:
                return None
            means = dict(zip(user.given, given))
            return re.sub(
                r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()),
                _parameters(found[0])[which],
            )
        if not given:
            return None
        if kind in _OF_PAIRS:
            if name == "insert" and count == 1:
                return ""
            if name in ("at", "find", "count", "erase", "contains", "try_emplace", "insert_or_assign"):
                return given[which] if which < 2 else None
            return None
        if name in ("push_back", "push_front", "push"):
            if kind in ("queue", "stack", "deque", "vector", "list", "priority_queue", "forward_list"):
                return given[0]
        if kind.endswith("set"):
            if name == "insert":
                return "" if self.a_list_of(self.text[at:], given[0]) else given[0]
            if name in ("find", "count", "erase", "contains"):
                return given[0]
        if name == "insert" and which == 1 and count == 2:
            return f"initializer_list<{given[0]}>"
        if name == "assign" and count == 1:
            return f"initializer_list<{given[0]}>"
        return None

    def a_list_of(self, written: str, held: str) -> bool:
        inside = written[1: self.F._closing_paren(written, 0)].strip()[1:-1]
        parts = [one.strip() for one in self.F._split_arguments(inside)]
        held = self.known(held)
        return self.number(held) or held == "string" or bool(parts) and all(
            one.startswith("{") for one in parts
        )

    def inserted(self, bare, receiver, index, shut, inside):
        """`m.insert({{k, v}, {k, v}});` through a container of its own."""

        held = self.kind_of(receiver, index)
        kind = self.known((held or "").replace("*", ""))
        name, given = _type_parts(kind)
        parts = [one.strip() for one in self.F._split_arguments(inside)]
        if name in _OF_PAIRS and not all(one.startswith("{") for one in parts):
            if len(parts) != 2:
                return None
            made = self.spell(f"pair<{given[0]}, {given[1]}>", inside.strip())
            return None if made is None else (index, shut + 1, made)
        begins = self.F._statement_holding(bare, index)
        after = re.compile(r"\s*\)\s*;").match(bare, shut + 1)
        if begins is None or after is None:
            return None
        whole = re.fullmatch(
            rf"\s*{re.escape(receiver)}\s*(?:\.|->)\s*insert\s*\(\s*", self.text[begins: index]
        )
        made = self.spell(kind, inside.strip())
        if whole is None or made is None or not made.startswith(kind + "{"):
            return None
        fresh = f"__py2bin_given_{index}"
        return begins, after.end(), (
            f" {{ {kind} {fresh}{made[len(kind):]}; "
            f"{self.text[begins: index].strip()}{fresh}.begin(), {fresh}.end()); }}"
        )


#: `struct Sub : Item`, whose brace opens a body and not a value of `Item`.
_A_DERIVED_CLASS = re.compile(r"\b(?:class|struct)\s+[A-Za-z_]\w*\s*(?:final\s*)?:(?!:)[^;{}()=]*$")
_STEP = re.compile(r"\s*(\.|->)?\s*(?:([A-Za-z_]\w*)|(\[[^\[\]]*\]))")

_A_DECLARATION = re.compile(
    r"((?:(?:const|static|constexpr|inline)\s+)*(?:(?:unsigned|signed|long|short)\s+)*"
    r"[A-Za-z_]\w*(?:\s*<[^;{}()=]*>)?(?:\s*const)?(?:\s*[*&]+\s*(?:const\s+)?|\s+))"
    r"([A-Za-z_]\w*)\s*((?:\[[^\[\]]*\]\s*)*)", re.S
)
