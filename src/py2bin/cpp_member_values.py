"""Values members are declared with, moved into the constructors.

    struct Part {                      struct Part {
        int id = next_id();                int id;
        Clock at = Clock::now();           Clock at;
    };                                     Part() : id(next_id()), at(Clock::now()) {}
                                           Part(int a) : id(a), at(Clock::now()) {}
                                           Part(int a, Clock b) : id(a), at(b) {} };

A constructor's own list is read with every call in it told apart, which the
value beside a declaration is not. Only a class one of whose values calls
something is rewritten, and a class this cannot rewrite whole is left alone.
"""

from __future__ import annotations

from . import patterns as re

_A_NAME = r"[A-Za-z_]\w*"
_CALLS = re.compile(r"[\w>\])}]\s*\(|[A-Za-z_>]\w*\s*\{")
_AN_ACCESS = re.compile(r"\s*(public|private|protected)\s*:(?!:)")
_NO_MEMBER = re.compile(r"(?:static|using|typedef|friend|template|operator|constexpr|inline|virtual|explicit)\b")
_A_TYPE_WITHIN = re.compile(r"(?:class|struct|union|enum)\b[^;{}()=]*(?:\{|$)")
#: Constructors written for a plain struct: one for each count of values.
_MOST_MEMBERS = 16


class _Member:
    def __init__(self, kind, name, bounds, value, braced, begins, ends, hidden):
        self.kind, self.name, self.bounds = kind, name, bounds
        self.value = value  # as written, without its `=`, or None
        self.braced = braced  # `T name{...}` or `T name = {...}`
        self.begins, self.ends = begins, ends  # of the value and its mark
        self.hidden = hidden

    def given(self, value: "str | None" = None) -> str:
        value = self.value if value is None else value
        if value == "nullopt" and self.kind.startswith("optional"):
            return f"{self.name}()"  # empty is what one made of nothing is
        if self.braced and re.match(r"\{\s*\{", value) and self.kind.endswith(">"):
            # What the elements are is read off the type in front of them.
            return f"{self.name}({self.kind}{value})"
        return f"{self.name}{value}" if self.braced else f"{self.name}({value})"


def in_constructors(text: str, F) -> str:
    text = _bases_constructors(text, F)
    at = 0
    while True:
        bare = F._without_literals(text)
        head = F._CLASS_HEAD.search(bare, at)
        if head is None:
            return text
        at = head.end()
        made = _rewritten(text, bare, head, F)
        if made is not None:
            text = made


def _bases_constructors(text: str, F) -> str:
    """`using B::B;` where `B` has its own from `A` in the same way."""

    for _deeper in range(8):
        made = F._inherited_constructors(text)
        if made == text:
            break
        text = made
    return text


def _pieces(bare: str, begins: int, ends: int, F) -> "list[tuple[int, int]] | None":
    """Where each declaration of a class body begins and ends."""

    found, since, at = [], begins, begins
    while at < ends:
        letter = bare[at]
        if letter in "([":
            shut = F._closing_paren(bare, at) + 1 if letter == "(" else bare.find("]", at) + 1
            if shut <= 0:
                return None
            at = shut
            continue
        if letter == "{":
            head = _AN_ACCESS.sub("", bare[since: at]).strip()
            at = F._matching(bare, at)
            after = bare[at: ends].lstrip()[:1]
            if (
                _A_TYPE_WITHIN.match(re.sub(r"^template\s*<[^;{}()]*>\s*", "", head)) is None
                and "(" in head and not re.search(r"(?<![=!<>])=(?!=)", _unsaid(head))
                and after not in (",", "{")
            ):
                found.append((since, at))  # a function's body
                since = at
            continue
        at += 1
        if letter == ";":
            found.append((since, at))
            since = at
    return found


def _unsaid(head: str) -> str:
    """A head without what its parentheses and angles hold."""

    out, depth = [], 0
    for index, letter in enumerate(head):
        if letter in "(<[":
            depth += 1
        elif letter in ")]" or letter == ">" and head[index - 1: index] not in ("-", "="):
            depth -= 1
        elif depth == 0:
            out.append(letter)
    return "".join(out).replace("operator", "")


def _member(text: str, bare: str, begins: int, ends: int, hidden: bool, F):
    """The member a declaration is, None where it is none, False if unread."""

    said = bare[begins: ends - 1]
    if not said.strip():
        return None
    lead = len(said) - len(said.lstrip())
    begins += lead
    said = said.strip()
    if _NO_MEMBER.match(said):
        return None
    if _A_TYPE_WITHIN.match(said):
        # `struct In { ... };` declares a type; with a name after it, a member.
        closing = said.find("{")
        if closing < 0 or said.startswith("union") or re.match(r"(?:struct|class)\s*\{", said):
            return None if closing < 0 else False
        return None if F._matching(said, closing) == len(said) else False
    mark, depth = len(said), 0
    for index, letter in enumerate(said):
        if letter in "<([":
            depth += 1
        elif letter in ")]" or letter == ">" and said[index - 1: index] not in ("-", "="):
            depth -= 1
        elif depth == 0 and letter in "={":
            mark = index
            break
    declared = said[:mark]
    if re.search(r"\boperator\s*$", declared):
        return None  # `bool operator==(...) const { ... }`, and no member called that
    if ")" in _angles_out(declared):
        # A method, declared or defined - or `int (*of)(int) = twice;`.
        return None if mark == len(said) or said[mark] == "{" or re.fullmatch(
            r"=\s*(?:0|default|delete)\s*", said[mark:]
        ) else False
    read = re.fullmatch(
        rf"((?:(?:const|volatile|mutable|unsigned|signed|long|short|struct|class|enum)\s+)*{_A_NAME}"
        rf"(?:\s*::\s*{_A_NAME})*(?:\s*<.*>)?(?:\s*::\s*{_A_NAME})*(?:\s*const\b)?(?:\s*[*&]+\s*(?:const\b)?|\s))\s*"
        rf"({_A_NAME})\s*((?:\[[^\[\]]*\]\s*)*)", declared, re.S,
    )
    if read is None:
        return False
    kind = " ".join(re.sub(r"\bmutable\b", " ", read.group(1)).split())
    if mark == len(said):
        return _Member(kind, read.group(2), read.group(3).strip(), None, False, 0, 0, hidden)
    first = mark + 1 if said[mark] == "=" else mark
    if len(F._split_arguments(said[first:])) != 1:
        return False
    value = text[begins + first: begins + len(said)].strip()
    return _Member(
        kind, read.group(2), read.group(3).strip(), value, value.startswith("{"),
        begins + len(declared.rstrip()), begins + len(said), hidden,
    )


def _angles_out(said: str) -> str:
    out, depth = [], 0
    for letter in said:
        depth += (letter == "<") - (letter == ">")
        if depth == 0:
            out.append(letter)
    return "".join(out)


def _rewritten(text: str, bare: str, head, F) -> "str | None":
    name = head.group(2)
    try:
        closing = F._matching(bare, head.end() - 1) - 1
    except ValueError:
        return None
    if "=" not in bare[head.end(): closing] and "{" not in bare[head.end(): closing]:
        return None
    pieces = _pieces(bare, head.end(), closing, F)
    if pieces is None:
        return None
    hidden = head.group(1) == "class"
    members, constructors = [], []
    for begins, ends in pieces:
        while (label := _AN_ACCESS.match(bare, begins, ends)) is not None:
            hidden = label.group(1) != "public"
            begins = label.end()
        made = re.compile(rf"\s*((?:(?:explicit|constexpr|inline)\s+)*){re.escape(name)}\s*\(").match(bare, begins, ends)
        if made is not None:
            constructors.append((made.end() - 1, ends))
            continue
        one = _member(text, bare, begins, ends, hidden, F)
        if one is False:
            return None
        if one is not None:
            members.append(one)
    moved = [
        one for one in members if one.value is not None and (
            _CALLS.search(F._without_literals(one.value))
            or _needs_a_list(one, text, F)
        ) and not one.bounds  # an array is filled where it is declared
    ]
    if not moved:
        return None
    edits = [(one.begins, one.ends, "") for one in moved]
    # Those defined outside the class, by its name.
    for made in re.finditer(
        rf"(?<![\w.>~]){re.escape(name)}\s*(?:<[^;{{}}()]*>\s*)?::\s*{re.escape(name)}\s*\(", bare
    ):
        constructors.append((made.end() - 1, len(bare)))
    if any(re.match(r"template\b", bare[b: e].lstrip()) and re.search(
        rf"(?<![\w~]){re.escape(name)}\s*\(", F._at_its_own_level(bare[b: e])
    ) for b, e in pieces):
        return None
    for opening, ends in constructors:
        change = _in_its_list(text, bare, opening, ends, name, moved, members, F)
        if change is False:
            return None
        if change is not None:
            edits.append(change)
    if not constructors:
        written = _written_out(text, bare, head, members, F)
        if written is None:
            return None
        edits.append((closing, closing, f" public: {written} "))
    for begins, ends, made in sorted(edits, reverse=True):
        text = text[:begins] + made + text[ends:]
    return text


def _words(value: str, F) -> "set[str]":
    bare = F._without_literals(value)
    return set(re.findall(rf"(?<![\w.])(?<!->)(?<!::)({_A_NAME})(?!\s*::)", bare))


def _in_its_list(text, bare, opening, ends, name, moved, members, F):
    """The values one constructor's list leaves out, put into it."""

    shut = F._closing_paren(bare, opening)
    after = re.compile(r"\s*(?:noexcept\b\s*)?").match(bare, shut + 1).end()
    takes = [one for one in F._split_arguments(bare[opening + 1: shut]) if one.strip()]
    if bare[after: after + 1] == ";":
        return None  # defined further on
    if bare[after: after + 1] == "=":
        if re.compile(r"=\s*delete\b").match(bare, after):
            return None
        stop = bare.find(";", after)
        copies = len(takes) == 1 and re.search(rf"\b{re.escape(name)}\b[^,]*&", takes[0])
        if copies:
            return None
        if takes:
            return False
        return after, stop + 1, f": {', '.join(one.given() for one in moved)} {{}}"
    if bare[after: after + 1] not in (":", "{"):
        return False
    said: "set[str]" = set()
    at = after
    if bare[after] == ":":
        at = after + 1
        while True:
            one = re.compile(rf"\s*({_A_NAME})(?:\s*::\s*{_A_NAME})*\s*(?:<[^;{{}}()]*>\s*)?([({{])").match(bare, at)
            if one is None:
                return False
            said.add(one.group(1))
            opened = one.end() - 1
            at = F._closing_paren(bare, opened) + 1 if bare[opened] == "(" else F._matching(bare, opened)
            comma = re.compile(r"\s*(?:\.\.\.\s*)?,").match(bare, at)
            if comma is None:
                break
            at = comma.end()
        if name in said:
            return None  # another constructor does it
    left = [one for one in moved if one.name not in said]
    if not left:
        return None
    parameters = {
        found.group(1) for one in takes
        if (found := re.search(rf"({_A_NAME})\s*(?:\[[^\]]*\]\s*)?$", one.partition("=")[0].strip()))
    }
    own = {one.name for one in members}
    written = []
    for one in left:
        hides = _words(one.value, F) & parameters
        if hides - own:
            return False
        value = one.value
        for word in hides:
            value = F._map_code(value, lambda part, word=word: re.sub(
                rf"(?<![\w.])(?<!->)(?<!::){re.escape(word)}\b", f"this->{word}", part
            ))
        written.append(one.given(value))
    return at, at, (", " if said else " : ") + ", ".join(written) + " "


def _plain(kind: str) -> str:
    return " ".join(re.sub(r"\b(?:const|volatile|struct|class|enum)\b", " ", kind).split())


def _a_number(kind: str, text: str, F) -> bool:
    plain = _plain(kind)
    return "*" in kind or bool(plain) and all(
        word in F._TYPE_WORDS or re.fullmatch(r"u?int(?:8|16|32|64)_t", word) for word in plain.split()
    ) or re.search(rf"\benum\s+(?:class\s+|struct\s+)?{re.escape(plain)}\b", text) is not None


def _is_built(kind: str, text: str, F) -> bool:
    """Whether an object of this type is made by a constructor the program has."""

    plain = _plain(kind)
    if not re.fullmatch(_A_NAME, plain) or plain in F._classes_shipped():
        return False
    head = F._class_body_of(text, plain)
    return head is not None and F._has_a_constructor(text, head)


def _needs_a_list(one: _Member, text: str, F) -> bool:
    """`Tag t{8};` and `vector<P> v{{1, 2}, {3}};`: read in a constructor's list."""

    if one.value == "nullopt":
        return True
    return one.braced and bool(one.value.strip("{} ")) and (
        _is_built(one.kind, text, F)
        or one.kind.endswith(">") and re.match(r"\{\s*\{", one.value) is not None
    )


def _copied_unseen(kind: str, text: str, F, seen=()) -> bool:
    """Whether one more copy or move of such a value cannot be observed."""

    if _a_number(kind, text, F) or "&" in kind:
        return True
    for named in re.findall(_A_NAME, kind):
        if named in seen or named in F._classes_shipped() or named in F._TYPE_WORDS:
            continue
        head = F._class_body_of(text, named)
        if head is None:
            continue
        inside = text[head.end(): F._matching(text, head.end() - 1) - 1]
        if named == "variant" and "__unbuilt_0" in inside:
            continue  # written for this unit, and copied as what it holds is
        if re.search(rf"~\s*{re.escape(named)}\b|\b{re.escape(named)}\s*\([^(),;{{}}]*&", inside):
            return False
        held = [one for _name, one in F._members_declared(inside)] + [head.group(3) or ""]
        if not all(_copied_unseen(one, text, F, (*seen, named)) for one in held if one):
            return False
    return True


def _written_out(text, bare, head, members, F) -> "str | None":
    """The constructors a class without any amounts to."""

    name = head.group(2)

    def alone(one) -> "str | None":
        """What the member holds where nothing is given for it."""

        if one.value is not None:
            moves = not one.bounds and (
                _CALLS.search(F._without_literals(one.value))
                or _needs_a_list(one, text, F)
            )
            return one.given() if moves else None
        if one.bounds or "&" in one.kind:
            return None
        return f"{one.name}()" if _a_number(one.kind, text, F) else None

    def built(count: int) -> str:
        takes, gives = [], []
        for index, one in enumerate(members):
            if index < count:
                takes.append(f"{one.kind} __py2bin_{one.name}")
                held = f"__py2bin_{one.name}"
                if not _a_number(one.kind, text, F) and "&" not in one.kind and "const" not in one.kind:
                    held = f"{F._TAKEN}({held})"
                gives.append(f"{one.name}({held})")
            elif (value := alone(one)) is not None:
                gives.append(value)
        return f"{name}({', '.join(takes)}){' : ' if gives else ''}{', '.join(gives)} {{}}"

    written = [built(0)]
    listed = not (head.group(3) or "").strip() and not any(one.hidden for one in members)
    if listed:
        most = next((index for index, one in enumerate(members) if one.bounds), len(members))
        if len(members) > _MOST_MEMBERS or not all(
            _copied_unseen(one.kind, text, F) for one in members
        ):
            # A list of values would be seen to move what it gives.
            if _given_a_list(bare, name):
                return None
            most = 0
        written += [built(count) for count in range(1, most + 1)]
    return " ".join(written)


def _given_a_list(bare: str, name: str) -> bool:
    """Whether an object of the class may be made from a list of values."""

    return re.search(
        rf"\b{re.escape(name)}\b(?:\s*<[^;{{}}()]*>)?(?:\s+{_A_NAME})?(?:\s*\[[^\]]*\])*\s*=?\s*\{{\s*[^\s}}]",
        re.sub(rf"\b(?:struct|class)\s+{re.escape(name)}\b[^;{{}}]*\{{", " ", bare),
    ) is not None or re.search(r"(?:\breturn|[(,])\s*\{\s*[^\s}]", bare) is not None
