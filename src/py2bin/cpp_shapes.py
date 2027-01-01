"""Shapes of declaration said in ones the passes read.

`enumerators_apart` is asked of every program; the rest are for one that is
read a second time:

    atomic_flag f = ATOMIC_FLAG_INIT;           atomic_flag f;
    const int N = 2; string d[N][N];            string d[2][2];
    for (auto &plane : a) for (auto &row : plane) ...   by position, where `a`
                                                has three dimensions or more
    struct S { template<class T> static T zero; };      a variable template
    A::In A::In::twice() { In r; ... }          `A::In r;`
    P p[] = {"x", 1, "y", 2};                   {{"x", 1}, {"y", 2}}
"""

from __future__ import annotations

from . import patterns as re

_A_NAME = r"[A-Za-z_]\w*"
#: Elements of an array of rows written out one by one, and no more.
_MOST_ELEMENTS = 256


def reshaped(text: str, F) -> str:
    text = _structs_in_unions_named(text, F)
    text = _flags_begun(text, F)
    text = _copies_of_this_owned(text, F)
    text = _moved_out_by_name(text, F)
    text = _lengths_from_lengths(text, F)
    text = _arms_apart(text, F)
    # `steady_clock::time_point`, which is one type here whatever the clock.
    if re.search(r"\bstruct\s+time_point\b", text):
        text = F._map_code(text, lambda part: re.sub(
            r"(?<![\w.>:])(?:steady|system|high_resolution)_clock\s*::\s*time_point\b",
            "time_point", part,
        ))
    text = _nested_named_in_full(text, F)
    text = _variables_outside(text, F)
    text = _sizes_as_numbers(text, F)
    text = _walked_by_position(text, F)
    text = _bound_by_member(text, F)
    return _aggregates_in_rows(text, F)


_AN_UNNAMED_STRUCT = re.compile(r"\bstruct\s*\{")
_A_TYPEDEF_UNION = re.compile(r"\btypedef\s+union\s*\{")
_A_CLASS_OPENS = re.compile(rf"\b(?:struct|class)\s+{_A_NAME}(?:\s*:[^;{{}}()]*)?\s*$")
_A_UNION_OPENS = re.compile(rf"\bunion\b(?:\s+{_A_NAME})?\s*$")


def _structs_in_unions_named(text: str, F) -> str:
    """`union { int r; struct { short w, h; } s; };`: the struct ahead of it.

    A type with no name cannot be asked what its members are; given one, and
    declared in front of the union, it is read as any other. `typedef union
    { ... } Wide;` is `union Wide { ... };` for the same reason, and a member
    of a struct with such a type is declared the same way.
    """

    at = 0
    while (found := _A_TYPEDEF_UNION.search(bare := F._without_literals(text), at)) is not None:
        at = found.end()
        shut = F._matching(bare, found.end() - 1)
        named = re.compile(rf"\s*({_A_NAME})\s*;").match(bare, shut)
        if named is not None:
            text = (
                f"{text[:found.start()]}union {named.group(1)} "
                f"{text[found.end() - 1: shut]};{text[named.end():]}"
            )
    count, at = 0, 0
    while True:
        bare = F._without_literals(text)
        found = _AN_UNNAMED_STRUCT.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._matching(bare, found.end() - 1)
        if re.compile(rf"\s*{_A_NAME}\s*[;\[,]").match(bare, shut) is None:
            continue
        # Out to the brace this stands in, over the ones closed before it.
        depth, opened = 0, found.start() - 1
        while opened >= 0 and (bare[opened] != "{" or depth):
            depth += (bare[opened] == "}") - (bare[opened] == "{")
            opened -= 1
        if opened < 0:
            continue
        since = max(0, opened - 200)
        union = _A_UNION_OPENS.search(bare[since: opened])
        if union is None and _A_CLASS_OPENS.search(bare[since: opened]) is None:
            continue
        begins = found.start() if union is None else since + union.start()
        ahead = re.compile(r"(?:\btypedef|\bstatic|\bconst)\s+$")
        while (word := ahead.search(bare[max(0, begins - 40): begins])) is not None:
            begins = max(0, begins - 40) + word.start()
        if (before := bare[:begins].rstrip()[-1:]) and before not in ";{}:>":
            continue
        name = f"__py2bin_in_union_{count}"
        count += 1
        text = (
            f"{text[:begins]}struct {name} {text[found.end() - 1: shut]}; "
            f"{text[begins: found.start()]}{name} {text[shut:]}"
        )
        at = begins


_MADE_OF_REFERENCES = re.compile(
    rf"\bauto\s*(?:&&?\s*)?(?:({_A_NAME})|\[([\w\s,]*)\])\s*=\s*(make_pair|make_tuple)\s*\("
)


_A_COPY_NAMED = re.compile(r"(?<=[;{}])(\s*)(pair|tuple)\s*(<)")


def references_held(text: str, F) -> str:
    """`pair<int &, int> q(n, 4);` as `auto q = make_pair(ref(n), (int)(4));`,
    which `references_in_pairs` reads.

    Read as it stands, `q.first++` moved the pointer the reference is kept
    as. Where it cannot be said the other way it is refused.
    """

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_COPY_NAMED.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_angle(bare, found.start(3))
        if shut < 0:
            continue
        kinds = [one.strip() for one in F._split_template_arguments(bare[found.end(): shut])]
        named = re.compile(rf"\s*({_A_NAME})\s*(=\s*(?=\{{))?([({{])").match(bare, shut + 1)
        if named is None or not any(one.endswith("&") for one in kinds):
            continue
        if named.group(3) == "(":
            ends = F._closing_paren(bare, named.start(3))
        else:
            ends = F._matching(bare, named.start(3)) - 1
        given = [one.strip() for one in F._split_arguments(text[named.end(): ends])] if ends > 0 else []
        made = []
        for kind, value in zip(kinds, given):
            if not kind.endswith("&"):
                made.append(f"({kind})({value})" if all(
                    word in F._TYPE_WORDS for word in kind.split()
                ) else value if F._deduced_type(value, text, found.start()) == kind else f"{kind}({value})")
            elif re.fullmatch(rf"{_A_NAME}(?:\s*(?:\.|->)\s*{_A_NAME}|\s*\[[^\[\]]*\])*", value):
                made.append(f"{'c' if 'const' in kind.split() else ''}ref({value})")
        if len(made) != len(kinds) or len(given) != len(kinds) or (
            re.search(r"\bclass\s+reference_wrapper\b", text) is None
        ) or len(kinds) > 3 or not re.match(r"\s*;", bare[ends + 1:]):
            raise F.CppTranslationError(
                "<c++>", F._line_of(text, found.start(2)),
                f"`{named.group(1)}` is a {found.group(2)} holding a reference; "
                f"hold a pointer to what it names",
            )
        text = (
            f"{text[:found.end(1)]}auto {named.group(1)} = make_{found.group(2)}"
            f"({', '.join(made)}){text[ends + 1:]}"
        )


def references_in_pairs(text: str, F) -> str:
    """`auto p = make_pair(ref(n), 1); p.first = 2;` writes to `n`.

    The pair C++ makes holds an `int &`, and the one here a `reference_wrapper`
    - which an assignment would point elsewhere. So what is held there is
    asked for by `get()` wherever the program names it.
    """

    if not re.search(r"\bclass\s+reference_wrapper\b|\bstruct\s+reference_wrapper\b", text):
        return text
    from .cpp_second_reading import _where_its_block_ends

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _MADE_OF_REFERENCES.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_paren(bare, found.end() - 1)
        if shut < 0:
            continue
        held = [
            index for index, one in enumerate(F._split_arguments(bare[found.end(): shut]))
            if re.match(r"\s*c?ref\s*\(", one)
        ]
        if not held:
            continue
        ends = _where_its_block_ends(bare, shut)
        rest = bare[shut: ends]
        listed = [one.strip() for one in (found.group(2) or "").split(",")]
        for name in [found.group(1)] if found.group(1) else [listed[i] for i in held if i < len(listed)]:
            if re.search(rf"(?:\bauto\b|[\w>])\s*[\s*&]\s*{name}\s*(?:=(?!=)|[;:{{])", re.sub(r"\breturn\b", "+", rest)):
                raise F.CppTranslationError(
                    "<c++>", F._line_of(text, found.start()),
                    f"`{name}` holds a reference and its name is declared again "
                    f"below; give the second one another name",
                )
        if found.group(1):
            name = found.group(1)
            ways = [rf"\bget\s*<\s*(?:{'|'.join(map(str, held))})\s*>\s*\(\s*{name}\s*\)"]
            if found.group(3) == "make_pair":
                ways.append(rf"(?<![\w.>]){name}\s*\.\s*(?:{'|'.join(('first', 'second')[one] for one in held if one < 2)})\b")
            named = re.compile(rf"(?:{'|'.join(ways)})" + r"(?!\s*\.\s*get\s*\()")
        else:
            named = re.compile(
                rf"(?<![\w.>])(?:{'|'.join(listed[one] for one in held if one < len(listed))})\b"
            )
        for one in reversed(list(named.finditer(rest))):
            place = shut + one.end()
            text = f"{text[:place]}.get(){text[place:]}"
        if found.group(1):
            text = _bound_from_the_pair(
                text, found.group(1), found.group(3) == "make_pair",
                # None where a pack is among them, whose number is not said here.
                0 if "..." in bare[found.end(): shut]
                else len(F._split_arguments(bare[found.end(): shut])),
                held, shut, F,
            )


def _bound_from_the_pair(
    text: str, name: str, paired: bool, many: int, held: "list[int]", since: int, F
) -> str:
    """The uses of such a pair as a whole, below where it is declared.

    `auto [a, b] = p;` names what the pair refers to, so those names are asked
    for by `get()` too, and `apply(f, p)` is given each of them. Any other use
    - `auto q = p;`, `p = q;`, `f(p)` - hands on what an assignment would point
    elsewhere, and is refused.
    """

    from .cpp_second_reading import _where_its_block_ends

    whole = re.compile(rf"(?<![\w.>]){name}\b(?!\s*\.\s*(?:first|second)\b)")
    at = since
    while True:
        bare = F._without_literals(text)
        used = whole.search(bare, at, _where_its_block_ends(bare, since))
        if used is None:
            return text
        at = used.end()
        ahead = bare[max(0, used.start() - 300): used.start()]
        if re.search(r"\bget\s*<\s*\d+\s*>\s*\(\s*$", ahead):
            continue
        given = None
        for given in re.finditer(r"(?<![\w.>])apply\s*(\()", bare[since: used.start()]):
            pass
        if given is not None and many and not F._parameter_lists(text, "", "apply") and (
            F._closing_paren(bare, since + given.start(1))
            == used.end() + len(bare[used.end():]) - len(bare[used.end():].lstrip())
        ) and bare[: used.start()].rstrip().endswith(","):
            each = ", ".join(
                (f"{name}.{('first', 'second')[one]}" if paired else f"get<{one}>({name})")
                + (".get()" if one in held else "") for one in range(many)
            )
            text = f"{text[:used.start()]}forward_as_tuple({each}){text[used.end():]}"
            at = used.start() + len(each) + len("forward_as_tuple()")
            continue
        bound = re.search(r"\bauto\s*&{0,2}\s*\[([\w\s,]*)\]\s*=\s*$", ahead)
        ended = re.compile(r"\s*;").match(bare, used.end())
        listed = [one.strip() for one in bound.group(1).split(",")] if bound is not None else []
        ends = _where_its_block_ends(bare, used.end())
        names = [listed[one] for one in held if one < len(listed)]
        if ended is None or not names or re.search(
            rf"(?:\bauto\b|[\w>])\s*[\s*&]\s*(?:{'|'.join(names)})\s*(?:=(?!=)|[;:{{])",
            re.sub(r"\b(?:return|else)\b", "+", bare[used.end(): ends]),
        ):
            raise F.CppTranslationError(
                "<c++>", F._line_of(text, used.start()),
                f"`{name}` holds a reference and is used here as a whole; "
                f"name what it holds one at a time",
            )
        for one in reversed(list(re.finditer(
            rf"(?<![\w.>])(?:{'|'.join(names)})\b(?!\s*\.\s*get\s*\()", bare[used.end(): ends]
        ))):
            place = used.end() + one.end()
            text = f"{text[:place]}.get(){text[place:]}"


def _flags_begun(text: str, F) -> str:
    """`ATOMIC_FLAG_INIT` is the clear flag, which is how each one is made."""

    if "ATOMIC_FLAG_INIT" not in text or re.search(
        r"#\s*define\s+ATOMIC_FLAG_INIT\b", text
    ) or not re.search(r"\bclass\s+atomic_flag\b", text):
        return text

    def begun(part: str) -> str:
        part = re.sub(r"\s*=\s*\{\s*ATOMIC_FLAG_INIT\s*\}", "", part)
        part = re.sub(r"\s*=\s*ATOMIC_FLAG_INIT\b", "", part)
        part = re.sub(
            rf"\b(atomic_flag\s+{_A_NAME})\s*[({{]\s*ATOMIC_FLAG_INIT\s*[)}}]", r"\1", part
        )
        return re.sub(r"([({])\s*ATOMIC_FLAG_INIT\s*([)}])", r"\1\2", part)

    return F._map_code(text, begun)


_AN_ENUM = re.compile(
    rf"(?<![\w.>])enum\s+(class\s+|struct\s+)?({_A_NAME})\s*(?::[^{{}};()]*)?\{{([^{{}}]*)\}}"
)


_BUILTIN = {
    "auto", "bool", "char", "const", "double", "float", "int", "long", "short",
    "signed", "unsigned", "void", "wchar_t", "size_t",
}


def _after_a_type(code: str, at: int, types: "set[str]") -> bool:
    """Whether the `>`, `*` or `&` at `at` ends a type, not `a > b` or `a & b`."""

    ahead = code[max(0, at - 400): at + 1]
    if ahead[-1] == ">":
        ahead = ahead.replace("<<", "  ").replace("->", "  ")
        depth = grouped = 0
        for index in range(len(ahead) - 1, -1, -1):
            if ahead[index] in ";{}":
                return False
            grouped += (ahead[index] == ")") - (ahead[index] == "(")
            if grouped < 0:
                return False
            depth += (ahead[index] == ">") - (ahead[index] == "<")
            if depth == 0:
                return True
        return False
    word = re.search(rf"({_A_NAME}|[)\]>])[\s*&]*$", ahead)
    if word is None:
        return True
    if word.group(1) in ("]", ")"):
        return False
    # A type from a header, not written here, is what a small `x` is not.
    return word.group(1) == ">" or word.group(1) in types or word.group(1).endswith("_t")


def names_declared(code: str) -> "set[str]":
    """Every name that stands where a declaration has one, literals blanked."""

    types = set(re.findall(
        rf"\b(?:class|struct|union|enum|typename|using|typedef\b[^;{{}}]*?)\s+({_A_NAME})\s*(?=[{{;:=,>])", code
    )) | _BUILTIN

    found = {
        one.group(2)
        for one in re.finditer(
            rf"(?:(?<![\w])({_A_NAME})\s|[>*&])\s*[*&]*\s*({_A_NAME})\s*(?=[;=,)\[({{:])", code
        )
        if one.group(1) not in _NOT_BEFORE_A_NAME
        and (one.group(1) is not None or _after_a_type(code, one.start(), types))
    }
    # `int num = 4, id = 1;`, `int a{1}, b{2};` - the ones after the first.
    for piece in re.split(r"[;{}]", code):
        if "," not in piece:
            continue
        first = _A_LIST_OF_NAMES.match(piece)
        if first is None or first.group(1) in _NOT_BEFORE_A_NAME:
            continue
        depth = 0
        for at in range(first.end(), len(piece)):
            depth += (piece[at] in "([<") - (piece[at] in ")]>")
            if piece[at] == "," and depth <= 0:
                named = re.compile(rf",\s*[*&\s]*({_A_NAME})\s*(?:[=\[(,]|$)").match(piece, at)
                if named is not None:
                    found.add(named.group(1))
    return found


_NOT_BEFORE_A_NAME = ("return", "case", "else", "throw", "goto", "new", "delete")
_A_LIST_OF_NAMES = re.compile(
    rf"\s*(?:for\s*\(\s*)?(?:({_A_NAME})[\w\s:]*(?:<[^()=]*>)?[\s*&]+{_A_NAME}\s*(?=[=,\[(])|(?=,))"
)


class _Nested:
    """An enumeration written in a class: where, whose, and what it lists."""

    def __init__(self, found, owner: str, names: "list[str]"):
        self.found, self.owner, self.names = found, owner, names
        self.scoped, self.name = bool(found.group(1)), found.group(2)


def _nested_apart(text: str, F) -> str:
    """Two classes' enumerations of one name, each named for its class.

    `Token::Kind` and `Node::Kind` are two types, and so are the plain ones
    whose enumerators are the same: outside its class each is a name of the
    file. And `Token::num` keeps meaning the enumerator where a local is
    called `num`: it has a second name that nothing else has.
    """

    bare = F._without_literals(text)
    enums = []
    for found in _AN_ENUM.finditer(bare):
        owner = F._enclosing_class(text, found.start())
        enums.append(_Nested(found, owner or "", [
            part.split("=")[0].strip()
            for part in F._split_arguments(found.group(3)) if part.strip()
        ]))
    if not enums:
        return text
    owned = [one.owner for one in enums]
    kinds = [one.name for one in enums]
    listed = [name for one in enums if not one.scoped for name in one.names]
    called = names_declared(_AN_ENUM.sub(";", bare))
    for one in enums:
        if not one.owner:
            if not one.scoped:
                text = _qualified_plainly(text, one, called, F)
            continue
        head = F._class_body_of(text, one.owner)
        if head is None or re.search(r"\btemplate\s*<[^;{}]*>\s*$", bare[: head.start()][-300:]):
            continue
        if not one.scoped and one.names:
            # `Token::Kind::num`, which a plain enumeration may be asked too.
            alone = kinds.count(one.name) == 1
            text = F._map_code(text, lambda part: re.sub(
                rf"(?<![\w.>:]){one.owner}\s*::\s*{one.name}\s*::\s*({'|'.join(map(re.escape, one.names))})\b"
                + (rf"|(?<![\w.>:]){one.name}\s*::\s*({'|'.join(map(re.escape, one.names))})\b" if alone else ""),
                lambda use: f"{one.owner}::{use.group(1) or alone and use.group(2)}", part,
            ))
        # `Leaf::leaf`, of an enumeration `Leaf` has from its base.
        through = _family_of(one.owner, set(owned) - {one.owner}, bare, F)[1:]
        if through:
            listed_here = [one.name, *([] if one.scoped else one.names)]
            text = F._map_code(text, lambda part: re.sub(
                rf"(?<![\w.>:])(?:{'|'.join(map(re.escape, through))})\s*::\s*"
                rf"({'|'.join(map(re.escape, listed_here))})\b(?!\s*\()",
                rf"{one.owner}::\1", part,
            ))
        names = {}
        if kinds.count(one.name) > 1 and (
            sum(1 for each in enums if (each.owner, each.name) == (one.owner, one.name)) == 1
        ):
            names[one.name] = f"{one.name}__of_{one.owner}"
        second = {}
        if not one.scoped:
            for name in one.names:
                if listed.count(name) > 1:
                    names[name] = f"{name}__of_{one.owner}"
                elif name in called:
                    second[name] = f"{name}__of_{one.owner}"
        if names:
            text = _renamed_in_class(text, one.owner, names, set(owned) - {one.owner}, F)
        if second:
            text = _given_second_names(text, one, names.get(one.name, one.name), second, F)
    return text


def _qualified_plainly(text: str, one: _Nested, called: "set[str]", F) -> str:
    """`Plain::Hi`, of an enumeration whose enumerators are names of the file."""

    if not one.names or not re.search(rf"(?<![\w.>:]){one.name}\s*::", text):
        return text
    second = {name: f"{name}__of_{one.name}" for name in one.names if name in called}
    if second:
        text = _given_second_names(text, one, one.name, second, F)
    any_of = "|".join(map(re.escape, one.names))
    return F._map_code(text, lambda part: re.sub(
        rf"(?<![\w.>:]){one.name}\s*::\s*({any_of})\b",
        lambda use: second.get(use.group(1), use.group(1)), part,
    ))


def _given_second_names(text: str, one: _Nested, name: str, second: "dict[str, str]", F) -> str:
    """`enum Kind { num, num__of_Token = num }`, and `Token::num` as that one."""

    for each in _AN_ENUM.finditer(F._without_literals(text)):
        if each.group(2) != name or (F._enclosing_class(text, each.start()) or "") != one.owner:
            continue
        written = [
            part + (f", {second[named]} = {named}" if named in second else "")
            for part in F._split_arguments(text[each.start(3): each.end(3)]) if part.strip()
            for named in [part.split("=")[0].strip()]
        ]
        text = text[: each.start(3)] + ",".join(written) + text[each.end(3):]
        break
    if not one.owner:
        return text
    any_of = "|".join(map(re.escape, second))
    return F._map_code(text, lambda part: re.sub(
        rf"(?<![\w.>:])({one.owner}\s*::\s*)({any_of})\b(?!\s*\()",
        lambda use: use.group(1) + second[use.group(2)], part,
    ))


def _family_of(owner: str, others: "set[str]", bare: str, F) -> "list[str]":
    """The class and every one derived from it that is none of `others`."""

    family = [owner]
    for _again in range(8):
        more = [
            head.group(2) for head in F._CLASS_HEAD.finditer(bare)
            if head.group(2) not in family and head.group(2) not in others
            and any(base in family for base in F._bases_of(head))
        ]
        if not more:
            break
        family += more
    return family


def _members_of(bare: str, begins: int, ends: int, F) -> "list[tuple[int, int]]":
    """Where each member of a class body is written, a method with its body."""

    out, start, at = [], begins, begins
    while at < ends:
        if bare[at] in "({":
            shut = F._closing_paren(bare, at) + 1 if bare[at] == "(" else F._matching(bare, at)
            if shut <= at:
                break
            closed = bare[at] == "{"
            at = shut
            if closed and re.compile(r"\s*[;,({=]").match(bare, at) is None:
                out.append((start, at))
                start = at
            continue
        at += 1
        if bare[at - 1] == ";":
            out.append((start, at))
            start = at
    out.append((start, ends))
    return out


def _renamed_in_class(text: str, owner: str, names: "dict[str, str]", others: "set[str]", F) -> str:
    """`names` of `owner` changed where they mean its own.

    Bare in the class, in what is derived from it and in the methods of
    either written outside; elsewhere after `Owner::`. Not in a method with
    something of its own called the same, which is what the name means there.
    """

    bare = F._without_literals(text)
    family = _family_of(owner, others, bare, F)
    any_of = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    alone = re.compile(rf"(?<![\w.:>])({any_of})\b")
    regions = []
    for one in family:
        head = F._class_body_of(text, one)
        if head is not None:
            regions += _members_of(bare, head.end(), F._matching(bare, head.end() - 1) - 1, F)
        for found in re.finditer(rf"(?<![\w.>:]){one}\s*::\s*(?:~?\s*{_A_NAME}|operator[^\w(]+(?:\(\s*\))?)\s*\(", bare):
            shut = F._closing_paren(bare, found.end() - 1)
            opens = re.compile(
                r"\s*(?:(?:const|noexcept)\b\s*)*(?::(?!:)[^;{}]*)?\{"
            ).match(bare, shut + 1) if shut > 0 else None
            if opens is not None and F._depth_at(bare, found.start()) == 0:
                regions.append((found.end(), F._matching(bare, opens.end() - 1)))
    for begins, ends in sorted(regions, reverse=True):
        hidden = names_declared(_AN_ENUM.sub(";", bare[begins: ends]))
        text = text[:begins] + F._map_code(text[begins: ends], lambda part: alone.sub(
            lambda one: one.group() if one.group(1) in hidden else names[one.group(1)], part
        )) + text[ends:]
    spelled = "|".join(map(re.escape, family))
    return F._map_code(text, lambda part: re.sub(
        rf"(?<![\w.>])(?:{spelled})\s*::\s*({any_of})\b(?=\s*(::\s*({_A_NAME}))?)",
        lambda one: f"{owner}::{names[one.group(1)]}", part,
    ))


def enumerators_apart(text: str, F) -> str:
    """An enumerator that something else is called too, named for its own.

    The qualifier in `Mode::count` comes off further down, and `count` is
    then whatever is nearest: a local, a parameter, another enumeration's.
    What names one is always the enumeration, or an alias of it. Not done
    where `using enum` brings the names out.
    """

    if not re.search(r"\benum\b", text):
        return text
    # `enum class [[nodiscard]] Err`: said of how it is used, not what it is.
    text = F._map_code(text, lambda part: re.sub(
        r"(\benum\s+(?:class\s+|struct\s+)?)\[\[[^\[\]]*\]\]\s*", r"\1", part
    ))
    text = _nested_apart(text, F)
    bare = F._without_literals(text)
    enums = list(_AN_ENUM.finditer(bare))
    if re.search(r"\busing\s+enum\b", bare):
        return text
    listed: "dict[str, set[str]]" = {}
    plain = set()
    for one in enums:
        listed.setdefault(one.group(2), set()).update(
            part.split("=")[0].strip()
            for part in F._split_arguments(one.group(3)) if part.strip()
        )
        if not one.group(1):
            plain.add(one.group(2))
    called = names_declared(_AN_ENUM.sub(";", bare))
    renamed: "dict[str, set[str]]" = {}
    for name, own in listed.items():
        if name in plain:
            continue
        others = set().union(*(each for other, each in listed.items() if other != name))
        if own & (others | called):
            renamed[name] = own & (others | called)
    for one in reversed(enums):
        names = renamed.get(one.group(2))
        if not names:
            continue
        any_of = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        text = text[: one.start(3)] + re.sub(
            rf"(?<![\w.:>])({any_of})\b", rf"\1__of_{one.group(2)}",
            text[one.start(3): one.end(3)],
        ) + text[one.end(3):]
    for name, names in renamed.items():
        aliases = re.findall(
            rf"\busing\s+({_A_NAME})\s*=\s*(?:{_A_NAME}\s*::\s*)*{re.escape(name)}\s*;", bare
        ) + re.findall(
            rf"\btypedef\s+(?:{_A_NAME}\s*::\s*)*{re.escape(name)}\s+({_A_NAME})\s*;", bare
        )
        spelled = "|".join(map(re.escape, [name, *aliases]))
        any_of = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        text = F._map_code(text, lambda part: re.sub(
            rf"(?<![\w.>])(?:{spelled})\s*::\s*({any_of})\b", rf"{name}::\1__of_{name}", part
        ))
    return text


def _copies_of_this_owned(text: str, F) -> str:
    """`make_unique<N>(*this)` as what it does, with the constructor in sight."""

    return F._map_code(text, lambda part: re.sub(
        rf"(?<![\w.>:])make_unique\s*<\s*({_A_NAME})\s*>\s*\(\s*\*\s*this\s*\)",
        r"unique_ptr<\1>(new \1(*this))", part,
    ))


def _moved_out_by_name(text: str, F) -> str:
    """`return std::move(s);` of a member: an object of what is answered first."""

    bare = F._without_literals(text)
    counter = 0
    for found in reversed(list(re.finditer(
        rf"(?<![\w.>])return\s+{F._TAKEN}\s*\(\s*(?:this\s*->\s*)?({_A_NAME})\s*\)\s*;", bare
    ))):
        owner = F._enclosing_class(text, found.start())
        head = F._class_body_of(text, owner) if owner else None
        if head is None:
            continue
        inside = text[head.end(): F._matching(bare, head.end() - 1) - 1]
        held = dict(F._members_declared(inside)).get(found.group(1), "")
        # Only one that is given back as what it is: an object of a class.
        named = re.fullmatch(rf"({_A_NAME})(?:\s*<[^;{{}}()]*>)?", held.strip())
        if named is None or named.group(1) in F._TYPE_WORDS:
            continue
        around = _answers_with(bare, text, found.start(), F)
        if around is None or re.sub(r"\s+", "", around) != re.sub(r"\s+", "", held):
            continue
        counter += 1
        moved = text[found.start(): found.end()].split("return", 1)[1].strip()[:-1]
        text = (
            text[: found.start()]
            + f"{{ {held.strip()} given__back_{counter}({F._TAKEN}<{held.strip()}>{moved[len(F._TAKEN):]}); return given__back_{counter}; }}"
            + text[found.end():]
        )
    return text


def _answers_with(bare: str, text: str, at: int, F) -> "str | None":
    """What the method around `at` answers, as its head spells it."""

    while True:
        at = F._enclosing_brace(bare, at)
        if at < 0:
            return None
        ahead = bare[max(0, at - 400): at]
        if re.search(r"\]\s*(?:\([^;{}]*\)\s*(?:mutable\s*|noexcept\s*)*)?(?:->[^;{}()]*)?$", ahead):
            return None  # a lambda's, which says it otherwise or not at all
        found = re.search(
            rf"(?:[;{{}}:]|\A)\s*((?:const\s+)?{_A_NAME}(?:\s*<[^;{{}}()]*>)?)\s+{_A_NAME}\s*"
            r"\([^;{}]*\)\s*(?:const\b|noexcept\b|override\b|&&|&|\s)*$", ahead,
        )
        if found is not None:
            return re.sub(r"^const\s+", "", found.group(1))


def _answers_named(bare: str, name: str) -> str:
    """The class a function of this name says it answers, or nothing."""

    said = re.search(rf"(?<![\w.>])({_A_NAME})\s+{re.escape(name)}\s*\([^;{{}}]*\)\s*(?:const\s*)?[{{;]", bare)
    return said.group(1) if said is not None and said.group(1) not in ("return", "new", "else") else ""


def _arms_apart(text: str, F) -> str:
    """`return p ? p->path() + "/" + name : name;` as the `if` it is.

    In a function that says it answers an object: each arm is made into that,
    and only the one chosen.
    """

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"(?<![\w.>])return\b").search(bare, at)
        if found is None:
            return text
        at = found.end()
        ends = F._statement_end(text, found.end())
        if ends < 0 or "?" not in bare[found.end(): ends]:
            continue
        level = F._outside_brackets(bare[found.end(): ends])
        asked = level.find("?")
        if asked < 0 or re.search(r"(?<![=!<>])=(?!=)|,", level):
            continue
        depth = 0
        parted = -1
        for index in range(asked, len(level)):
            depth += level[index] == "?"
            if level[index] == ":" and "::" not in level[max(0, index - 1): index + 2]:
                depth -= 1
                if depth == 0:
                    parted = index
                    break
        answers = _answers_with(bare, text, found.start(), F) if parted > 0 else None
        if answers is None or all(word in F._TYPE_WORDS for word in answers.split()):
            continue
        holds = answers.split("<")[0].strip()
        if holds != "string" and F._class_body_of(text, holds) is None:
            continue
        inside = text[found.end(): ends]
        if any(
            F._class_body_of(text, one) is not None
            for word in re.findall(r"([A-Za-z_]\w*)\s*[({]", bare[found.end(): found.end() + asked])
            for one in (word, _answers_named(bare, word))
        ):
            # An object made to ask it lasts until the whole of it is over.
            continue
        arms = [
            # A local named by a `return` is moved from; one a choice names is
            # copied, and so it is said to be.
            f"{answers.strip()}({arm})" if re.fullmatch(_A_NAME, arm)
            and arm not in ("nullptr", "nullopt", "true", "false", "this", "NULL") else arm
            for arm in (inside[asked + 1: parted].strip(), inside[parted + 1:].strip())
        ]
        made = (
            f"if ({inside[:asked].strip()}) {{ return {arms[0]}; }} else {{ return {arms[1]}; }}"
        )
        made += "\n" * (text.count("\n", found.start(), ends) - made.count("\n"))
        text = text[: found.start()] + made + text[ends + 1:]
        at = found.start()


def _lengths_from_lengths(text: str, F) -> str:
    """A `duration` of the program's own, built from another of them.

    The class takes one of each the program spells, and so does a unit a
    length of the program's own may become.
    """

    built = "    duration(R given) { __r = given; }\n"
    if text.count(built) != 1:
        return text
    bare = F._without_literals(text)
    ticks = {
        name: " ".join(ratio.split())
        for name, ratio in re.findall(rf"\busing\s+({_A_NAME})\s*=\s*(ratio\s*<[^<>;]*>)\s*;", bare)
    }
    ticks.update(
        (name, " ".join(ratio.split()))
        for ratio, name in re.findall(rf"\btypedef\s+(ratio\s*<[^<>;]*>)\s*({_A_NAME})\s*;", bare)
    )
    spelled: "dict[tuple[str, str], None]" = {}
    for given in re.findall(
        r"(?<![\w.>])duration\s*<((?:[^<>;{}]|<[^<>;{}]*>)*)>", bare
    ):
        parts = [" ".join(one.split()) for one in F._split_template_arguments(given)]
        if not parts or not all(word in F._TYPE_WORDS for word in parts[0].split()):
            continue
        tick = parts[1] if len(parts) > 1 else "ratio<1, 1>"
        tick = ticks.get(tick, tick)
        if re.fullmatch(r"ratio\s*<[\s\d,]+>", tick) is None:
            continue
        numbers = ", ".join([*re.findall(r"\d+", tick), "1"][:2])
        spelled[parts[0], f"ratio<{numbers}>"] = None
    if not spelled:
        return text
    lengths = "".join(
        f"    duration(const duration<{count}, {tick} > &__d) {{ "
        f"if (P::__each() == {tick}::__each()) {{ __r = (R)__d.__r; }} "
        f"else {{ __r = (R)((double)__d.__r * {tick}::__each() / P::__each()); }} }}\n"
        for count, tick in spelled
    ) if len(spelled) > 1 else ""
    text = text.replace(built, built + lengths)
    for unit, each in F._CHRONO_UNITS.items():
        own = f"    {unit}(long long given) {{ __n = given; }}\n"
        if text.count(own) != 1:
            continue
        text = text.replace(own, own + "".join(
            f"    {unit}(const duration<{count}, {tick} > &__d) "
            f"{{ __n = (long long)((double)__d.__r * {tick}::__each() / {each}.0); }}\n"
            for count, tick in spelled if count not in ("float", "double", "long double")
        ))
    return text


def _nested_named_in_full(text: str, F) -> str:
    """In a method written outside a class two deep, that class by its path."""

    head = re.compile(
        rf"(?<![\w.>:])((?:{_A_NAME}\s*::\s*){{2,}})(~?\s*{_A_NAME}|operator\s*[^\s\w(]+)\s*\("
    )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = head.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if F._depth_at(bare, found.start()) != 0:
            continue
        shut = F._closing_paren(bare, found.end() - 1)
        opens = re.compile(r"\s*(?:(?:const|noexcept|override)\b\s*)*(?::(?!:)[^;{}]*)?\{").match(
            bare, shut + 1
        )
        if shut < 0 or opens is None:
            continue
        path = [one.strip() for one in found.group(1).split("::") if one.strip()]
        if F._class_body_of(text, path[0]) is None:
            continue
        closing = F._matching(bare, opens.end() - 1)
        inside = text[found.end(): closing]
        for deep in range(2, len(path) + 1):
            name = path[deep - 1]
            if name in path[: deep - 1]:
                break
            inside = F._map_code(inside, lambda part: re.sub(
                rf"(?<![\w.>:~])(?<!:\s){re.escape(name)}\b(?!\s*::\s*{re.escape(name)}\b)",
                "::".join(path[:deep]), part,
            ))
        text = text[: found.end()] + inside + text[closing:]
        at = found.end() + len(inside)


_A_STATIC_VARIABLE = re.compile(
    r"(?<![\w$])template\s*<([^<>{};]*)>\s*((?:(?:static|constexpr|inline|const)\s+)+)"
    rf"([A-Za-z_][\w\s:*]*?[\s*])({_A_NAME})\s*(=(?!=)[^;{{}}]*)?;"
)


def _variables_outside(text: str, F) -> str:
    """A class's static variable template as one the file has of its own."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_STATIC_VARIABLE.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if "static" not in found.group(2).split() or "..." in found.group(1):
            continue
        owner = F._enclosing_class(text, found.start())
        head = next(F._heads_of(text, owner), None) if owner else None
        if head is None or F._depth_at(bare, head.start()) != 0 or re.search(
            r"\btemplate\s*<[^;{}]*>\s*$", bare[: head.start()]
        ):
            continue
        name = found.group(4)
        ends = F._matching(bare, head.end() - 1)
        inside = bare[head.end(): found.start()] + bare[found.end(): ends - 1]
        own = {
            one.group(1) for one in re.finditer(
                rf"({_A_NAME})\s*(?=[;=,(\[{{])", F._at_its_own_level(inside)
            )
        }
        given = {one[0] for one in F._template_parameters(found.group(1))} | {"sizeof"}
        if (own - given) & set(re.findall(_A_NAME, found.group(5) or "")):
            continue  # said of the class, whose names it may not be read with
        outside = f"{owner}__of_any_{name}"
        words = found.group(2).replace("static", " ").split()
        declared = " ".join([*words, found.group(3).strip()])
        moved = ""
        if found.group(5):
            value = text[found.start(5): found.end(5)]
            moved = f"template<{found.group(1)}> {declared} {outside} {value};\n"
        elif not re.search(rf"\b{owner}\s*::\s*{name}\b\s*(?:=(?!=)|;|\{{)", bare):
            continue
        begins = head.start()
        text = (
            text[:begins] + moved + text[begins: found.start()]
            + "\n" * text.count("\n", found.start(), found.end()) + text[found.end():]
        )
        grown = len(moved)
        within = F._map_code(text[begins + grown: ends + grown], lambda part: re.sub(
            rf"(?<![\w.>:]){re.escape(name)}(?=\s*<)", outside, part
        ))
        text = text[: begins + grown] + within + text[ends + grown:]
        text = F._map_code(text, lambda part: re.sub(
            rf"(?<![\w.>:]){re.escape(owner)}\s*::\s*(?:template\s+)?{re.escape(name)}\b",
            outside, part,
        ))
        at = begins


def _sizes_as_numbers(text: str, F) -> str:
    """`string d[N][N];` with each `N` a constant in sight, as its number."""

    from .cpp_constant_values import settled

    declared = re.compile(
        rf"(?<=[;{{}}])\s*(?:(?:static|const)\s+)*({_A_NAME})(?:\s*<[^;{{}}()]*>)?\s+{_A_NAME}\s*"
        r"((?:\[[^\[\];{}]*\]\s*)+)(?=[;={])"
    )
    edits = []
    bare = F._without_literals(text)
    for found in declared.finditer(bare):
        if found.group(1) in F._NOT_A_TYPE or found.group(1) in F._TYPE_WORDS:
            continue
        if not re.search(r"[A-Za-z_]", found.group(2)):
            continue
        parameters = F._in_force_at(text, found.start(2)).parameters
        for size in re.finditer(r"\[([^\[\]]*[A-Za-z_][^\[\]]*)\]", found.group(2)):
            if set(re.findall(_A_NAME, size.group(1))) & set(parameters):
                continue
            worth = settled(size.group(1), text, F, found.start(2))
            if worth is not None and worth[0] > 0:
                begins = found.start(2)
                edits.append((begins + size.start(1), begins + size.end(1), str(worth[0])))
    for begins, ends, number in reversed(edits):
        text = text[:begins] + number + text[ends:]
    return text


_A_WALK = re.compile(
    rf"(?<![\w.>])for\s*\(\s*((?:const\s+)?{_A_NAME}(?:\s*<[^;{{}}()]*>)?(?:\s+const)?)\s*"
    rf"(&&|&|)\s*({_A_NAME})\s*:\s*({_A_NAME}(?:(?:\.|->){_A_NAME})*)((?:\[__py2bin_row_\d+\])*)\s*\)"
)


def _what_is_walked(over: str, text: str, bare: str, at: int, F) -> "tuple[str, list[str]] | None":
    """The element type and the bounds of an array of arrays, or None.

    One in sight of two dimensions is walked already where it is read.
    """

    if not over.isidentifier():
        from .cpp_braced_members import member_of

        held, _dot, name = re.sub(r"->", ".", over).rpartition(".")
        read = "this" == held and F._enclosing_class(text, at) or F._deduced_type(
            over[: -len(name)].rstrip(".->"), text, at
        )
        owner = re.sub(r"\b(?:const|struct|class)\b|[*&]", " ", str(read or "")).strip()
        member = member_of(bare, owner, name) if owner.isidentifier() else None
        if member is None or member.referenced or len(member.bounds) < 2:
            return None
        return f"{member.kind}{' *' * member.stars}", member.bounds
    seen = F._bounds_in_sight(over, text, at)
    if seen is not None and seen[1]:
        return seen if len(seen[1]) > 2 else None
    # Taken by reference, bounds and all: `const int (&x)[3][2]`.
    taken = None
    for taken in re.finditer(
        rf"([A-Za-z_][\w ]*?)\s*\(\s*&\s*{re.escape(over)}\s*\)\s*((?:\[[^\[\]]+\]\s*){{2,}})",
        bare[:at],
    ):
        pass
    if taken is not None:
        opens = bare.find("{", taken.end())
        if 0 <= opens < at and ";" not in bare[taken.end(): opens] and F._matching(bare, opens) > at:
            return taken.group(1).strip(), re.findall(r"\[([^\[\]]+)\]", taken.group(2))
        return None
    if seen is not None:
        return None
    for one in re.finditer(
        rf"(?<=[;}}])\s*(?:(?:static|const)\s+)*([A-Za-z_][\w ]*?)\s+{re.escape(over)}\s*"
        r"((?:\[[^\[\]]+\]\s*){3,})[;={]", bare[:at],
    ):
        if F._depth_at(bare, one.start(1)) == 0:
            return one.group(1), re.findall(r"\[([^\[\]]+)\]", one.group(2))
    return None


def _walked_by_position(text: str, F) -> str:
    """Loops over an array of three dimensions or more, each by its position.

    What a row is called is the row itself, `a[i]`, wherever the body says it:
    C has no reference to an array of arrays.
    """

    counter = 0
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_WALK.search(bare, at)
        if found is None:
            return text
        at = found.end()
        held, mark, name, over, taken = found.groups()
        over = re.sub(r"\s+", "", over)
        seen = _what_is_walked(over, text, bare, found.start(), F)
        if seen is None:
            continue
        deep = taken.count("[")
        left = len(seen[1]) - deep
        many = F._folded_integer(seen[1][deep], text, found.start()) if left > 0 else None
        if many is None:
            continue
        ends = F._end_of_statement(bare, found.end())
        body = text[found.end(): ends]
        code = bare[found.end(): ends]
        if re.search(
            rf"[\w>*&]\s+[*&]*(?:{re.escape(name)}|{re.escape(over)})\s*[=;,:\[({{)]",
            re.sub(r"\b(?:return|else|case|throw|delete)\b", ";", code),
        ):
            continue  # another of that name inside
        counter += 1
        index = f"__py2bin_row_{counter}"
        place = f"{over}{taken}[{index}]"
        opened = f"for (unsigned long {index} = 0; {index} < {many}; {index} = {index} + 1)"
        if left > 1:
            if not mark or "auto" not in held.split():
                continue
            body = F._map_code(body, lambda part: re.sub(
                rf"(?<![\w.]){re.escape(name)}\b(?<!->{re.escape(name)})", place, part
            ))
            written = f"{opened} {body}"
        else:
            kind = re.sub(r"\bauto\b", lambda _one: seen[0], held)
            if mark == "&&":
                mark = "&"
            written = f"{opened} {{ {kind} {mark}{name} = {place}; {body} }}"
        text = text[: found.start()] + written + text[ends:]
        at = found.start() + len(opened)


_ROWS_GIVEN = re.compile(
    rf"(?<=[;{{}}])(\s*)(static\s+)?((?:const\s+)?)({_A_NAME})\s+({_A_NAME})\s*"
    r"((?:\[\s*\d*\s*\]\s*)+)(=\s*)?\{"
)


def _aggregates_in_rows(text: str, F) -> str:
    """An array of plain structs that hold objects, one brace list an element.

    With one dimension the braces left out are written in. With more, a local
    array is given its elements one by one: `P a[2][2]; a[0][0] = P{"a", 1};`.
    """

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _ROWS_GIVEN.search(bare, at)
        if found is None:
            return text
        at = found.end()
        lead, fixed, constant, kind, name, bounds, _equals = found.groups()
        head = F._class_body_of(text, kind)
        if head is None or head.group(3) or F._has_a_constructor(text, head):
            continue
        inside = text[head.end(): F._matching(bare, head.end() - 1) - 1]
        members = F._members_declared(inside)
        if not members or any(not _one_value(held, text, F) for _name, held in members):
            continue
        if any(
            re.search(rf"\b{re.escape(one)}\s*\[", F._without_literals(inside)) for one, _held in members
        ):
            continue  # an array takes as many values as it has places
        closing = F._matching(bare, found.end() - 1)
        ended = re.compile(r"\s*;").match(bare, closing)
        if ended is None:
            continue
        sizes = re.findall(r"\d+|(?<=\[)\s*(?=\])", bounds)
        inner = [int(one) if one.strip() else 0 for one in sizes][1:]
        values = [
            one.strip() for one in F._split_arguments(text[found.end(): closing - 1])
            if one.strip()
        ]
        rows = _elements_braced(values, inner, len(members), F)
        if rows is None:
            continue
        if not inner:
            made = "{" + ", ".join(rows) + "}"
            if rows != values:
                text = text[: found.end() - 1] + made + text[closing:]
            continue
        first = int(sizes[0]) if sizes[0].strip() else len(rows)
        total = first
        for one in inner:
            total *= one
        if (
            fixed or constant.strip() or total > _MOST_ELEMENTS or len(rows) > first
            or F._depth_at(bare, found.start(4)) == 0 or F._enclosing_class(text, found.start(4))
            == kind
        ):
            continue
        written = [f"{lead}{kind} {name}[{first}]{''.join(f'[{one}]' for one in inner)};"]
        for place, value in _each(rows, [first, *inner], F):
            written.append(f"{name}{place} = {kind}{value};")
        made = " ".join(written)
        made += "\n" * max(0, text.count("\n", found.start(), ended.end()) - made.count("\n"))
        text = text[: found.start()] + made + text[ended.end():]
        at = found.start() + len(made)


def _one_value(held: str, text: str, F) -> bool:
    """Whether a member takes one value, so that values can be counted."""

    if "[" in held or "&" in held:
        return False
    if "*" in held:
        return True
    plain = re.sub(r"\b(?:const|volatile|struct|class)\b", " ", held).strip()
    if plain == "string" or plain and all(word in F._TYPE_WORDS for word in plain.split()):
        return True
    return re.search(rf"\benum\s+(?:class\s+|struct\s+)?{re.escape(plain)}\b", text) is not None


def _elements_braced(values: "list[str]", inner: "list[int]", members: int, F):
    """The values with every row's and every element's braces, or None."""

    def one(waiting: "list[str]", sizes: "list[int]"):
        if waiting[0].startswith("{"):
            own = [
                each.strip() for each in F._split_arguments(waiting.pop(0)[1:-1]) if each.strip()
            ]
            if not sizes:
                return "{" + ", ".join(own) + "}" if len(own) <= members else None
            made = many(own, sizes)
            return None if own else made
        if sizes:
            return many(waiting, sizes)
        # A value in its own braces cannot start here, and nor can an object
        # of the class: that is the whole element, which is not told apart.
        taken = []
        while waiting and len(taken) < members:
            if waiting[0].startswith("{") or not re.match(
                r"[-+]?[\d.]|\"|'|true\b|false\b|nullptr\b", waiting[0]
            ):
                return None
            taken.append(waiting.pop(0))
        return "{" + ", ".join(taken) + "}"

    def many(waiting: "list[str]", sizes: "list[int]"):
        made = []
        while waiting and len(made) < sizes[0]:
            each = one(waiting, sizes[1:])
            if each is None:
                return None
            made.append(each)
        return "{" + ", ".join(made) + "}"

    waiting, out = list(values), []
    while waiting:
        made = one(waiting, inner)
        if made is None:
            return None
        out.append(made)
    return out


def _each(rows: "list[str]", sizes: "list[int]", F):
    """Every element's place and its braces, the ones left out as `{}`."""

    for index in range(sizes[0]):
        row = rows[index] if index < len(rows) else "{}"
        if len(sizes) == 1:
            yield f"[{index}]", row
            continue
        own = [one.strip() for one in F._split_arguments(row[1:-1]) if one.strip()]
        for place, value in _each(own, sizes[1:], F):
            yield f"[{index}]{place}", value


_BOUND_AS_WALKED = re.compile(
    rf"(?<![\w.>])for\s*\(\s*(?:const\s+)?auto\s*(?:const\s*)?&{{0,2}}\s*(\[([\w\s,]*)\])\s*:\s*"
    rf"({_A_NAME}(?:(?:\.|->){_A_NAME})*)\s*\)"
)

_HOLDS_PAIRS = re.compile(r"(?:unordered_)?(?:multi)?map(?:__|\s*<)")
_HOLDS_ONE_KIND = re.compile(r"(?:vector|deque|list|(?:multi)?set)__(\w+)")


def _bound_by_member(text: str, F) -> str:
    """`for (auto &[k, v] : m) sort(v.begin(), v.end());` by the members bound.

    What a binding names has a type once the container is written out, and a
    call that has to know it sooner - to a template - reads `one.second`.
    """

    counter = 0
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _BOUND_AS_WALKED.search(bare, at)
        if found is None:
            return text
        at = found.end()
        names = [one.strip() for one in found.group(2).split(",")]
        members = _members_walked(F._deduced_type(found.group(3), text, found.start()), text, F)
        if len(members) != len(names) or len(set(names)) != len(names):
            continue
        ends = F._end_of_statement(bare, found.end())
        code = bare[found.end(): ends]
        if any(_said_again(one, code) for one in names):
            continue
        counter += 1
        made = f"py2bin_walked_{counter}"
        means = {one: f"{made}.{member}" for one, member in zip(names, members)}
        spoken = re.compile(rf"(?<![\w.])(?<!->)(?<!::)({'|'.join(map(re.escape, names))})\b(?!\s*::)")
        body = F._map_code(
            text[found.end(): ends], lambda part: spoken.sub(lambda one: means[one.group(1)], part)
        )
        text = f"{text[:found.start(1)]}{made}{text[found.end(1): found.end()]}{body}{text[ends:]}"


def _members_walked(held: "str | None", text: str, F) -> "list[str]":
    """What each element of a container has for members, or none known."""

    held = re.sub(r"\b(?:const|struct|class)\b|[&*]", " ", held or "").strip()
    if _HOLDS_PAIRS.match(held):
        return ["first", "second"]
    one = _HOLDS_ONE_KIND.fullmatch(held)
    if one is None:
        return []
    if one.group(1).startswith("pair__"):
        return ["first", "second"]
    members = F._members_a_binding_names(text, one.group(1)) or []
    if any(said.extents or said.spelled.endswith("&") for said in members):
        return []
    return [said.name for said in members]


def _said_again(name: str, code: str) -> bool:
    """Whether the code declares the name anew, or captures it by name."""

    code = re.sub(r"\b(?:return|else|case|throw|delete|not|and|or)\b", ";", code)
    return re.search(
        rf"(?:[\w>]\s+|[\w>]\s*[*&]+|[\w>]\s+[*&]+){name}\s*[=;,:\[({{)](?!=)"
        rf"|(?:\bauto\b[\s&]*|[=(,;{{}}]\s*)\[[^\[\]]*\b{name}\b", code
    ) is not None
