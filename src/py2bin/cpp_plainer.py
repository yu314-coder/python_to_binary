"""C++ said again in the words the rest of the translator reads.

Used only for a program that was refused as it was written; see
`cpp_second_reading`. Each of these is the same program in other words: a
member that is a reference is the pointer it is stored as, a reference to a
value made here is that value with a name, and what an assignment answers is
the object assigned to.
"""

from __future__ import annotations

from . import patterns as re
from .cpp_constant_values import type_named
from .cpp_reached import reached_by_name
from .cpp_spelled_out import _Braces, spelled_out

_PATH = r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[[^\[\]();{}]*\])*"
_A_PATH = re.compile(_PATH)
_ASSIGNS = r"(?:[-+*/%&|^]|<<|>>)?=(?!=)"


def said_plainer(text: str, F) -> str:
    text = _references_spaced(text, F)
    text = _rows_owned(text, F)
    text = _exchanged(text, F)
    text = _named_by_their_parts(text, F)
    text = _casts_to_references(text, F)
    text = _news_apart(text, F)
    text = _literals_beside_strings(text, F)
    text = _members_inside(text, F)
    text = _parameters_as_casts(text, F)
    text = _own_by_name(text, F)
    text = _members_made_by_calls(text, F)
    text = _functions_as_lambdas(text, F)
    text = _answers_as_they_are(text, F)
    text = _commas_ahead(text, F)
    text = reached_by_name(text, F, _Braces)
    text = spelled_out(text, F)
    text = _reference_members_as_pointers(text, F)
    text = _values_kept(text, F)
    text = _pointers_referred_to(text, F)
    text = _what_is_assigned_to(text, F)
    return _the_one_chosen(text, F)


def _references_spaced(text: str, F) -> str:
    """`L&&b = make();` with the name apart from its type."""

    return F._map_code(text, lambda part: re.sub(
        r"([;{}]\s*(?:const\s+)?[A-Za-z_]\w*(?:<[^;{}()]*>)?)\s*&&\s*([A-Za-z_]\w*)\s*(?==[^=])",
        r"\1 && \2 ", part,
    ))


def _rows_owned(text: str, F) -> str:
    """`unique_ptr<int[]>` and `make_unique<int[]>(n)` by the library's own
    names for the holder of an array."""

    bare = F._without_literals(text)
    for found in reversed(list(re.finditer(
        r"(?<![.\w>])(?:std\s*::\s*)?(unique_ptr|make_unique)\s*(<)", bare
    ))):
        bare = F._without_literals(text)
        ends = F._closing_angle(bare, found.start(2))
        if ends < 0:
            continue
        row = re.compile(r"\s*\[\s*\]\s*$").search(bare[found.end(): ends])
        if row is None:
            continue
        held = text[found.end(): found.end() + row.start()]
        name = "__unique_row" if found.group(1) == "unique_ptr" else "__make_unique_row"
        text = f"{text[:found.start()]}{name}<{held}>{text[ends + 1:]}"
    return text


def _bare(spelled: str, F) -> str:
    spelled = spelled.strip()
    while spelled.startswith("(") and F._closing_paren(spelled, 0) == len(spelled) - 1:
        spelled = spelled[1:-1].strip()
    return spelled


def _plain_type(held: "str | None") -> str:
    return " ".join(
        re.sub(r"\b(?:const|volatile|struct)\b|&", " ", held or "").split()
    )


def _is_a_number(kind: str, F) -> bool:
    return bool(kind) and all(word in F._ARITHMETIC_WORDS for word in kind.split())


# -- members that are references ------------------------------------------------

_A_REFERENCE_MEMBER = re.compile(
    r"(?:(?<=[;{}:])|(?<=\A))(\s*(?:(?:const|volatile|struct|unsigned|signed|long|short)\s+)*"
    r"[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?(?:\s+const)?\s*(?:\*\s*(?:const\b\s*)?)*)"
    r"&\s*([A-Za-z_]\w*)\s*(?=;)"
)


def _reference_members_as_pointers(text: str, F) -> str:
    """`struct Log { ostream &out; };` with `out` the pointer it is stored as."""

    shipped = F._classes_shipped()
    done: "set[str]" = set()
    while True:
        bare = F._without_literals(text)
        found = None
        for head in F._CLASS_HEAD.finditer(bare):
            owner = head.group(2)
            if owner in shipped or owner in done or owner.startswith("__"):
                continue
            ends = F._matching(bare, head.end() - 1) - 1
            level = F._at_its_own_level(bare[head.end(): ends])
            members = [one.group(2) for one in _A_REFERENCE_MEMBER.finditer(level)]
            if members:
                found = (owner, members)
                break
        if found is None:
            return text
        done.add(found[0])
        text = _one_class_with_pointers(text, found[0], found[1], F)


def references_read_as_pointers(source: str, made: str, F) -> "tuple[str, str] | None":
    """A member that is a reference in the program and read in the C as the
    pointer it is held as: `if (q->c)` asks whether there is a pointer.

    The class and the member of the first one found. A reference to an object
    of a class is left out: its pointer is what a call on it is given.
    """

    bare_source = F._without_literals(source)
    shipped = F._classes_shipped()
    members: "dict[str, set[str]]" = {}
    for head in F._CLASS_HEAD.finditer(bare_source):
        if head.group(2) in shipped or head.group(2).startswith("__"):
            continue
        inside = bare_source[head.end(): F._matching(bare_source, head.end() - 1) - 1]
        if "&" not in inside:
            continue
        for one in _A_REFERENCE_MEMBER.finditer(F._at_its_own_level(inside)):
            members.setdefault(one.group(2), set()).add(head.group(2))
    if not members:
        return None
    bare = F._without_literals(made)
    fields: "dict[str, dict[str, str]]" = {name: {} for name in members}
    for head in re.finditer(r"\bstruct\s+([A-Za-z_]\w*)\s*\{([^{}]*)\}", bare):
        for one in head.group(2).split(";"):
            named = re.fullmatch(r"\s*(.*?)([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*", one, re.S)
            if named is not None and named.group(2) in fields and head.group(1) not in shipped:
                fields[named.group(2)][head.group(1)] = named.group(1)
    classes = {name for owned in fields.values() for name in owned}
    classes |= {head.group(1) for head in re.finditer(r"\bstruct\s+([A-Za-z_]\w*)\s*\{", bare)}
    for name, owners in members.items():
        held = {
            owner for owner, spelled in fields[name].items()
            if (owner in owners or any(owner.startswith(f"{one}__") for one in owners))
            and "*" in spelled
            and F._class_named(spelled) not in classes
        }
        if not held:
            continue
        for used in re.finditer(rf"(?:\.|->)\s*{name}\b(?!\s*\()", bare):
            receiver = F._receiver_before(bare, used.start()).strip()
            begins = bare.rfind(receiver, 0, used.start()) if receiver else used.start()
            before = bare[max(0, begins - 200): begins].rstrip(" (\t\n")
            if before.endswith("*"):
                continue
            given = re.compile(r"\s*=(?!=)").match(bare, used.end()) is not None
            if receiver == "this" and given:
                continue
            if re.search(rf"(?:\.|->)\s*{name}\s*=$", before):
                continue  # one object's copied from another's
            if set(fields[name]) <= held:
                return sorted(held)[0], name
            kind = None
            if receiver.isidentifier():
                for one in re.finditer(
                    rf"\b([A-Za-z_]\w*)\s*\**\s*\b{receiver}\s*(?=[;=,)\[])", bare[: used.start()]
                ):
                    if one.group(1) not in ("return", "else"):
                        kind = one.group(1)
            elif receiver.endswith(")"):
                called = re.match(r"[(*&\s]*([A-Za-z_]\w*)\s*\(", receiver)
                answers = called and re.search(
                    rf"\b([A-Za-z_]\w*)\s*\*\s*{called.group(1)}\s*\([^;{{}}]*\)\s*\{{", bare
                )
                kind = answers.group(1) if answers else None
            if kind in held:
                return kind, name
    return None


def _parameter_names(parameters: str, F) -> "set[str]":
    names = set()
    for one in F._split_arguments(parameters):
        named = re.search(r"([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*$", one.partition("=")[0])
        if named is not None:
            names.add(named.group(1))
    return names


def _classes_over(text: str, owner: str, members: "list[str]", F) -> "dict[str, list[str]]":
    """Each class built on `owner`, with those of its members it does not hide."""

    bare = F._without_literals(text)
    inherits: "dict[str, tuple[list[str], str]]" = {}
    for name, opens, closes, listed in F._class_definitions(bare):
        inherits[name] = (
            re.findall(r"[A-Za-z_]\w*", F._outside_angles(listed)),
            F._at_its_own_level(bare[opens + 1: closes - 1]),
        )
    found = {owner: list(members)}
    while True:
        more = {
            name: [
                one for one in dict.fromkeys(
                    each for base in bases for each in found.get(base, ())
                )
                if re.search(rf"[\w>*&]\s*[\s*&]{re.escape(one)}\s*[;=,\[{{]", level) is None
            ]
            for name, (bases, level) in inherits.items()
            if name not in found and any(base in found for base in bases)
        }
        if not more:
            break
        found.update(more)
    del found[owner]
    return {name: held for name, held in found.items() if held}


def _methods_of(text: str, bare: str, owner: str, members: "list[str]", F):
    spans = []
    for head in F._heads_of(bare, owner):
        spans.append((head.end(), F._matching(bare, head.end() - 1) - 1, True, members))
    for method in re.finditer(
        rf"(?<![\w>]){re.escape(owner)}\s*(?:<[^;{{}}()]*>\s*)?::\s*~?(?:operator[^;{{}}()]*|\w+)\s*\(", bare
    ):
        shut = F._closing_paren(bare, method.end() - 1)
        opens = re.compile(r"[^;{}]*(?:\{)").match(bare, shut + 1)
        # Past `: a{x}`, whose braces are not the body.
        body = _where_the_body_opens(bare, shut + 1, F)
        if opens is None or body < 0:
            continue
        spans.append((method.start(), F._matching(bare, body), False, members))
    return spans


def _family_and_arguments(held: str, bare: str, F) -> "tuple[str, list[str]]":
    """`list<P>`, or the `list__P` a copy of it will be called, taken apart."""

    held = held.strip()
    if "<" in held:
        opened = held.index("<")
        inside = held[opened + 1: held.rfind(">")]
        return held[:opened].strip(), [one.strip() for one in F._split_template_arguments(inside)]
    if next(F._heads_of(bare, held), None) is None:
        for cut in re.finditer(r"__", held):
            family, rest = held[: cut.start()], held[cut.end():]
            if family and all(
                next(F._heads_of(bare, one), None) is not None for one in (family, rest)
            ):
                return family, [rest]
        # `map__int_P` says where one argument ends only beside the spelling
        # it was made from. The longest that fits: a default adds to a name.
        best: "tuple[str, list[str]]" = (held, [])
        longest = 0
        for one in re.finditer(r"(?<![\w.])([A-Za-z_]\w*)\s*<", bare):
            family = one.group(1)
            if not held.startswith(f"{family}__"):
                continue
            shut = F._closing_angle(bare, one.end() - 1)
            if shut < 0:
                continue
            given = [each.strip() for each in F._split_template_arguments(bare[one.end(): shut])]
            named = F._instantiated_name(family, given)
            if (held == named or held.startswith(f"{named}_")) and len(named) > longest:
                best, longest = (family, given), len(named)
        return best
    return held, []


def _parameters_of_the_template(bare: str, head: int, F) -> "list[str]":
    """The names in `template <typename T, typename C = deque<T> >` before a class."""

    begins = bare.rfind("template", 0, head)
    opened = bare.find("<", begins) if begins >= 0 else -1
    shut = F._closing_angle(bare, opened) if 0 <= opened < head else -1
    if shut < 0 or bare[shut + 1: head].strip():
        return []
    return [
        one.partition("=")[0].split()[-1]
        for one in F._split_template_arguments(bare[opened + 1: shut]) if one.partition("=")[0].strip()
    ]


def _given_to(name: str, bare: str, at: int) -> "str | None":
    """What an `auto` of the name was made from, the nearest one above."""

    nearest = None
    for one in re.finditer(
        rf"\bauto\b\s*(?:const\s*)?&{{0,2}}\s*(?:{re.escape(name)}|\[([\w\s,]*\b{re.escape(name)}\b[\w\s,]*)\])"
        r"\s*(=(?!=)|:(?!:))\s*", bare[:at]
    ):
        nearest = one
    if nearest is None:
        return None
    depth = 0
    for index in range(nearest.end(), len(bare)):
        letter = bare[index]
        if letter in "([{":
            depth += 1
        elif letter in ")]}":
            depth -= 1
        if depth < 0 or letter in ";," and not depth:
            given = f"({bare[nearest.end(): index].strip()})"
            if nearest.group(2) == ":":
                given = f"(*{given}.begin())"
            if nearest.group(1) is None:
                return given
            # One of the names of a pair's two members.
            listed = [one.strip() for one in nearest.group(1).split(",")]
            return f"{given}.{('first', 'second')[listed.index(name)]}" if len(listed) == 2 else None
    return None


def _member_answers(held: str, name: str, called: bool, bare: str, F) -> "str | None":
    """The type `name` has in the class `held`, a template not written out yet."""

    family, given = _family_and_arguments(held, bare, F)
    for head in F._heads_of(bare, family):
        level = F._at_its_own_level(bare[head.end(): F._matching(bare, head.end() - 1) - 1])
        ends = r"\s*\(" if called else r"\s*[;=\[{]"
        declared = re.search(
            rf"(?:(?<=[;{{}}:])|(?<=\A))\s*((?:[\w]|::|<[^;{{}}()]*>|[\s*&])+?)(?<!\w)"
            rf"{re.escape(name)}{ends}", level,
        )
        if declared is None:
            continue
        spelled = " ".join(
            word for word in declared.group(1).replace("&", " ").split()
            if word not in ("const", "static", "inline", "virtual", "typename", "mutable")
        )
        if not re.search(r"[A-Za-z_]", spelled):
            continue
        aliased = re.search(rf"\btypedef\s+([^;{{}}]+?)\s+{re.escape(spelled)}\s*;", level)
        if aliased is not None:
            spelled = aliased.group(1)
        names = _parameters_of_the_template(bare, head.start(), F)
        named = dict(zip(names, given))
        if any(one in names[len(given):] for one in re.findall(r"[A-Za-z_]\w*", spelled)):
            return None
        return re.sub(r"[A-Za-z_]\w*", lambda one: named.get(one.group(), one.group()), spelled)
    return None


def _reached(expression: str, text: str, bare: str, at: int, F) -> "str | None":
    """What a chain names, read step by step through templates not written yet.

    `li.front()` with `list<P> li`, `found->second` with an iterator.
    """

    spelled = expression.strip()
    while spelled.startswith("(") and F._closing_paren(spelled, 0) == len(spelled) - 1:
        spelled = spelled[1:-1].strip()
    if spelled.startswith("*"):
        held = _reached(spelled[1:], text, bare, at, F)
        if held is None:
            return None
        if held.rstrip().endswith("*"):
            return held.rstrip()[:-1].strip()
        return _member_answers(held, "operator*", True, bare, F)
    called = spelled.endswith(")")
    chain = spelled
    if called:
        opened = F._opening_paren(spelled, len(spelled) - 1)
        chain = spelled[: max(opened, 0)].rstrip()
    elif spelled.endswith("]"):
        depth, opened = 0, len(spelled) - 1
        while opened >= 0:
            depth += {"]": 1, "[": -1}.get(spelled[opened], 0)
            if not depth:
                break
            opened -= 1
        held = _reached(spelled[: max(opened, 0)], text, bare, at, F)
        if held is None:
            return None
        if held.rstrip().endswith("*"):
            return held.rstrip()[:-1].strip()
        return _member_answers(held, "operator[]", True, bare, F)
    step = re.search(r"(\.|->)\s*([A-Za-z_]\w*)$", chain)
    if step is None:
        read = F._deduced_type(spelled, text, at)
        if read is not None and re.search(
            rf"\b(?:typename|class)\s+{re.escape(F._class_named(read))}\b(?!\s*[:{{;])", bare
        ):
            # A template's parameter: another function's name, read for this.
            read = None
        if read is None and spelled.isidentifier():
            given = _given_to(spelled, bare, at)
            if given is not None and re.search(rf"(?<!\w){spelled}(?!\w)", given) is None:
                read = _reached(given, text, bare, at, F)
        return read
    held = _reached(chain[: step.start()], text, bare, at, F)
    if held is not None and step.group(1) == "->":
        if held.rstrip().endswith("*"):
            held = held.rstrip()[:-1].strip()
        else:
            held = _member_answers(held, "operator->", True, bare, F)
            held = held and held.replace("*", "", 1).strip()
    return held and _member_answers(held, step.group(2), called, bare, F)


def _one_class_with_pointers(text: str, owner: str, members: "list[str]", F) -> str:
    built = any(F._has_a_constructor(text, head) for head in F._heads_of(text, owner))
    order: "list[str]" = []
    if not built:
        head = next(F._heads_of(text, owner))
        inside = text[head.end(): F._matching(F._without_literals(text), head.end() - 1) - 1]
        _given, shared = F._members_given_and_shared(inside)
        order = [name for name, _held in F._members_declared(inside) if name not in shared]
    word = "|".join(map(re.escape, members))
    inherits = _classes_over(text, owner, members, F)
    # What is reached from outside, asked of the text as the program wrote it.
    edits: "list[tuple[int, int, str]]" = []
    bare = F._without_literals(text)
    alone = {
        name for name in members
        if sum(
            1 for head in F._CLASS_HEAD.finditer(bare)
            if re.search(
                rf"[\w>*&]\s*[\s*&]{name}\s*[;=,\[{{]",
                F._at_its_own_level(bare[head.end(): F._matching(bare, head.end() - 1) - 1]),
            )
        ) == 1
    }
    # The one class of the program's own with a member of the name, wherever
    # the program could mean no other: a pair's are the only ones it names of
    # the classes that come with the headers.
    theirs = F._classes_shipped()
    shipped = [
        (head.start(), F._matching(bare, head.end() - 1))
        for head in F._CLASS_HEAD.finditer(bare)
        if head.group(2) in theirs or head.group(2).startswith("__")
    ]
    nearly_alone = {
        name for name in members
        if name not in ("first", "second") and sum(
            1 for head in F._CLASS_HEAD.finditer(bare)
            if head.group(2) not in theirs and re.search(
                rf"[\w>*&]\s*[\s*&]{name}\s*[;=,\[{{]",
                F._at_its_own_level(bare[head.end(): F._matching(bare, head.end() - 1) - 1]),
            )
        ) == 1
    }
    for used in re.finditer(rf"(?:\.|->)\s*({word})\b(?!\s*\()", bare):
        receiver = F._receiver_before(bare, used.start())
        if not receiver:
            continue
        begins = used.start() - len(receiver)
        while bare[begins: used.start()].strip() != receiver.strip() and begins > 0:
            begins -= 1
        if receiver.strip() == "this":
            held = F._enclosing_class(text, used.start())
        else:
            read = F._deduced_type(text[begins: used.start()].strip(), text, used.start())
            held = F._class_named((read or "").split("<")[0].replace("&", " "))
            if held not in (owner, *inherits):
                chain = text[begins: used.start()].strip()
                if bare[used.start(): used.end()].lstrip().startswith("->"):
                    chain = f"*({chain})"
                read = _reached(chain, text, bare, used.start(), F)
                held = "" if read is None else F._class_named(read.split("<")[0])
            if read is None and used.group(1) in nearly_alone and not any(
                begins < used.start() < ends for begins, ends in shipped
            ):
                held = owner
            elif read is None and used.group(1) not in alone and not any(
                begins < used.start() < ends for begins, ends in shipped
            ):
                raise F.CppTranslationError(
                    "<c++>", F._line_of(text, used.start()),
                    f"py2bin cannot read what `{text[begins: used.start()].strip()}` is, and "
                    f"`{used.group(1)}` is a reference in {owner} and no reference in another class",
                )
            if held not in (owner, *inherits) and used.group(1) in alone:
                # No other class has a member of the name, so whatever the
                # receiver reads as, this is the one it reaches.
                held = owner
        if held == owner or used.group(1) in inherits.get(held or "", ()) or receiver.strip() == "this" and held is None and used.group(1) in alone:
            edits.append((begins, used.end(), f"(*{text[begins: used.end()].strip()})"))
    # And inside the class, and those built on it, by name alone.
    spans = []
    for named, mine in [(owner, members), *inherits.items()]:
        spans += _methods_of(text, bare, named, mine, F)
    for begins, ends, whole, mine in spans:
        if whole:
            for head in re.finditer(r"(~?[A-Za-z_]\w*|operator[^;{}()]*(?:\(\s*\))?)\s*(\()", bare[begins: ends]):
                opened = begins + head.start(2)
                if F._depth_at(bare[begins: ends], head.start()) != 0:
                    continue
                shut = F._closing_paren(bare, opened)
                body = _where_the_body_opens(bare, shut + 1, F)
                if shut < 0 or body < 0 or body >= ends:
                    continue
                edits.extend(_inside_a_method(text, bare, opened, shut, body, mine, owner, F))
        else:
            opened = bare.index("(", begins)
            shut = F._closing_paren(bare, opened)
            body = _where_the_body_opens(bare, shut + 1, F)
            edits.extend(_inside_a_method(text, bare, opened, shut, body, mine, owner, F))
    # Each member itself, and the lists an aggregate is built from.
    for head in F._heads_of(bare, owner):
        inside = head.end()
        level = F._at_its_own_level(bare[inside: F._matching(bare, inside - 1) - 1])
        for one in _A_REFERENCE_MEMBER.finditer(level):
            at = inside + level.index("&", one.end(1))
            edits.append((at, at + 1, "*"))
    if not built:
        for given in F._GIVEN_A_LIST.finditer(bare):
            if given.group(1) != owner or re.search(
                r"\b(?:struct|class)\s*$", bare[max(0, given.start() - 20): given.start()]
            ):
                continue
            at = given.end()
            closing = F._matching(bare, given.start(2)) - 1
            for index, value in enumerate(F._split_arguments(bare[at: closing])):
                if index < len(order) and order[index] in members and value.strip():
                    start = at + len(value) - len(value.lstrip())
                    stop = at + len(value.rstrip())
                    edits.append((start, start, "&("))
                    edits.append((stop, stop, ")"))
                at += len(value) + 1
    return _put_in(text, edits)


def _put_in(text: str, edits: "list[tuple[int, int, str]]") -> str:
    """The edits made, one inside another leaving the outer's own ends."""

    pieces: "list[tuple[int, int, str]]" = []
    for start, end, fresh in edits:
        if end > start and fresh.startswith("(*"):
            # Two marks instead of the whole, so what is inside is edited too.
            pieces += [(start, 0, "(*"), (end, 2, ")")]
        elif end > start:
            pieces.append((start, 1, fresh))
        else:
            pieces.append((start, 0 if fresh.startswith("&") else 2, fresh))
    gone = {start for start, order, fresh in pieces if order == 1}
    out, at = [], 0
    # What closes at a place goes before what opens there.
    for start, order, fresh in sorted(set(pieces), key=lambda one: (one[0], {2: 0, 0: 1, 1: 2}[one[1]])):
        out.append(text[at: start])
        out.append(fresh)
        at = start + (1 if order == 1 and start in gone else 0)
    out.append(text[at:])
    return "".join(out)


def _where_the_body_opens(bare: str, at: int, F) -> int:
    """The `{` of a function's body, past what it gives its members."""

    ahead = re.compile(r"(?:\s*(?:const|noexcept|override|final)\b(?:\s*\([^()]*\))?)*\s*(:(?!:)|\{|->)?").match(bare, at)
    if ahead is None or ahead.group(1) is None:
        return -1
    if ahead.group(1) == "{":
        return ahead.end() - 1
    if ahead.group(1) == "->":
        opens = re.compile(r"[^;{}]*\{").match(bare, at)
        return opens.end() - 1 if opens is not None else -1
    index = ahead.end()
    while True:
        one = re.compile(r"\s*[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?\s*([({])").match(bare, index)
        if one is None:
            return -1
        opened = one.start(1)
        index = (
            F._closing_paren(bare, opened) + 1 if bare[opened] == "("
            else F._matching(bare, opened)
        )
        more = re.compile(r"\s*(,|\{)").match(bare, index)
        if more is None:
            return -1
        if more.group(1) == "{":
            return more.end() - 1
        index = more.end()


def _inside_a_method(text, bare, opened, shut, body, members, owner, F):
    """The members named in one method, each the pointer reached through."""

    edits = []
    taken = _parameter_names(bare[opened + 1: shut], F)
    index = shut + 1
    ahead = re.compile(r"\s*(?:noexcept\b\s*)?:(?!:)").match(bare, index)
    if ahead is not None:
        # What each member is given, in front of the body.
        index = ahead.end()
        while index < body:
            one = re.compile(r"\s*([A-Za-z_][\w:]*)(?:\s*<[^;{}()]*>)?\s*([({])").match(bare, index)
            if one is None:
                break
            start = one.end()
            stop = (
                F._closing_paren(bare, start - 1) if one.group(2) == "("
                else F._matching(bare, start - 1) - 1
            )
            if one.group(1) in members:
                given = bare[start: stop].strip()
                if given.isidentifier():
                    edits.append((start, start, "&"))
                else:
                    edits += [(start, start, "&("), (stop, stop, ")")]
            edits.extend(_named_there(bare, start, stop, set(members) - taken))
            index = stop + 1
            more = re.compile(r"\s*,").match(bare, index)
            if more is None:
                break
            index = more.end()
    ends = F._matching(bare, body)
    inside = bare[body: ends]
    from .cpp_second_reading import _where_its_block_ends

    hidden: "list[tuple[str, int, int]]" = []
    for name in members:
        for one in re.finditer(
            rf"(?:[\w>][\s*&]+|,\s*[*&]*\s*)({re.escape(name)})\s*(?:=(?!=)|[;,({{\[:)])", inside_plain := _no_statements(inside)
        ):
            at = one.start(1)
            if one.group().startswith(",") and re.search(
                r"(?:^|[;{}(])\s*(?:const\s+)?[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?[\s*&]+[A-Za-z_]\w*\s*(?:=[^;{}]*|,[^;{}()]*)?$",
                inside_plain[: one.start()],
            ) is None:
                continue
            if not one.group().startswith(",") and not _begins_a_declaration(
                inside_plain, at, one.group()[-1], F
            ):
                continue
            opened = inside_plain.rfind("(", 0, at)
            shut = F._closing_paren(inside_plain, opened) if opened >= 0 else -1
            ends_at = (
                F._end_of_statement(inside_plain, shut + 1) if shut > at
                else _where_its_block_ends(inside_plain, at)
            )
            hidden.append((name, body + at, body + ends_at))
    edits.extend(
        one for one in _named_there(bare, body, ends, set(members) - taken)
        if not any(
            name == bare[one[0]: one[1]] and start <= one[0] < stop for name, start, stop in hidden
        )
    )
    return edits


_A_TYPE_IN_FRONT = re.compile(
    r"\s*(?:(?:const|volatile|static|constexpr|struct|class|unsigned|signed|long|short)\s+)*"
    r"[A-Za-z_][\w:]*(?:\s*<[^;{}]*>)?(?:\s*const\b)?[\s*&]+"
)


def _begins_a_declaration(plain: str, at: int, after: str, F) -> bool:
    """Whether what stands in front of the name at `at` is its type.

    `int &c = n;` and `[](int c)`, and not `v > c;` or `f(k * c)`.
    """

    start = max(plain.rfind(one, 0, at) for one in ";{}(")
    head = plain[start + 1: at]
    if start >= 0 and plain[start] == "(":
        before = plain[:start].rstrip()
        if before.endswith("]"):
            head = F._split_template_arguments(head)[-1]
        elif re.search(r"\bcatch$", before) is None and (
            after == ")" or re.search(r"\b(?:for|if|while|switch)$", before) is None
        ):
            return False
    return _A_TYPE_IN_FRONT.fullmatch(head) is not None


def _no_statements(inside: str) -> str:
    """With `return` and the like marked: what follows declares nothing."""

    # As long as it was, so that a place in the one is that place in the other.
    return re.sub(
        r"\b(?:return|else|delete|throw|case|new|do|goto|co_return)\b",
        lambda one: (";" if one.group() in ("else", "do") else "+").ljust(len(one.group())), inside,
    )


def _named_there(bare: str, begins: int, ends: int, names: "set[str]"):
    if not names:
        return []
    word = "|".join(map(re.escape, sorted(names)))
    return [
        (begins + one.start(), begins + one.end(), f"(*{one.group()})")
        for one in re.finditer(rf"(?<![\w.:])(?<!->)(?:{word})\b(?!\s*::)", bare[begins: ends])
    ]


# -- references to what is made here --------------------------------------------

_A_REFERENCE_GIVEN = re.compile(
    r"(?:(?<=[;{}])|(?<=\)))(\s*)((?:const\s+)?(?:(?:unsigned|signed|long|short)\s+)*[A-Za-z_][\w:]*"
    r"(?:\s*<[^;{}()]*>)?(?:\s+const)?)\s*(&&?)\s*([A-Za-z_]\w*)\s*=(?!=)([^;{}]*);"
)


def _values_kept(text: str, F) -> str:
    """`const string &s = "x";` is a string of its own, kept as long as `s` is."""

    from .cpp_forwarding import _given_as

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_REFERENCE_GIVEN.search(bare, at)
        if found is None:
            return text
        at = found.end() - 1
        spelled = " ".join(found.group(2).split())
        fixed = re.search(r"\bconst\b", spelled) is not None
        if spelled.split()[0] in ("return", "delete", "else", "auto") or "auto" in spelled.split():
            continue
        if found.group(3) == "&" and not fixed or F._depth_at(bare, found.start(4)) == 0:
            continue
        value = text[found.start(5): found.end(5)].strip()
        kind = _plain_type(spelled)
        held = F._deduced_type(value, text, found.start())
        given = _plain_type(held)
        windows = F._UNIT_TARGET.startswith("windows")
        if type_named(given, windows) and type_named(given, windows) == type_named(kind, windows):
            given = kind  # `long int` is `long`
        literal = re.match(r'(?:u8|[LuU])?"', value) is not None
        if not (
            literal and kind.split("<")[0].rpartition("::")[2] in F._CLASS_NAMES | {"string", "wstring"}
            or _is_a_number(kind, F) and (
                _is_a_number(given, F) and given != kind
                or _given_as(F, value, text, found.start()) == "r"
            )
        ):
            continue
        text = (
            f"{text[: found.end(1)]}{spelled} {found.group(4)} = {value};{text[found.end():]}"
        )


# -- references to pointers -----------------------------------------------------

_A_POINTER_REFERRED_TO = re.compile(
    r"(?<=[;{}])(\s*)((?:const\s+)?[A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?\s*\*(?:\s*\*)*)\s*&\s*"
    rf"([A-Za-z_]\w*)\s*=\s*({_PATH})\s*;"
)


def _pointers_referred_to(text: str, F) -> str:
    """`int *&q = h;` as a pointer to `h`, with `q` what that reaches."""

    from .cpp_second_reading import _where_its_block_ends

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_POINTER_REFERRED_TO.search(bare, at)
        if found is None:
            return text
        at = found.end()
        if F._depth_at(bare, found.start(3)) == 0:
            continue
        name, ends = found.group(3), _where_its_block_ends(bare, found.end())
        if re.search(rf"[\w>][\s*&]+{re.escape(name)}\s*(?:=(?!=)|[;,(\[{{:)])", _no_statements(bare[at: ends])):
            continue  # another of that name in there
        place = text[found.start(4): found.end(4)]
        if place.isidentifier() and not re.search(
            rf"[\w>][\s*&]+{re.escape(place)}\s*(?:=(?!=)|[;,(\[{{:)])", _no_statements(bare[at: ends])
        ):
            made, reached = "", place
        else:
            made, reached = f"{found.group(2)}*{name}__at = &{place};", f"(*{name}__at)"
        rest = F._map_code(text[at: ends], lambda part: re.sub(
            rf"(?<![\w.:])(?<!->){re.escape(name)}\b", reached, part
        ))
        text = f"{text[: found.end(1)]}{made}{rest}{text[ends:]}"
        at = found.end(1) + len(made)


# -- what an assignment answers --------------------------------------------------

_BEGINS = r"(?:(?<=[;{}])|(?<=\belse))(\s*)"
_A_REFERENCE_TO_AN_ASSIGNMENT = re.compile(
    _BEGINS + r"((?:const\s+)?[A-Za-z_][\w:]*(?:\s+[A-Za-z_]\w*)*\s*&\s*[A-Za-z_]\w*)\s*=\s*([^;{}]*);"
)
_AN_ASSIGNMENT_GONE_ON_FROM = re.compile(_BEGINS + r"\(")
_A_CALL_ALONE = re.compile(_BEGINS + r"((?:[A-Za-z_]\w*\s*(?:\.|->)\s*)*[A-Za-z_]\w*)\s*(\()")


def _changed(spelled: str, F) -> "tuple[str, str] | None":
    """`a = 5`, `a += 2`, `++a`: the statement it is, and the place it answers."""

    spelled = _bare(spelled, F)
    stepped = re.fullmatch(rf"(\+\+|--)\s*(.*)", spelled, re.S)
    if stepped is not None:
        within = _bare(stepped.group(2), F)
        if _A_PATH.fullmatch(within):
            return f"{stepped.group(1)}{within};", within
        inner = _changed(within, F)
        if inner is None:
            return None
        return f"{inner[0]} {stepped.group(1)}{inner[1]};", inner[1]
    given = re.match(rf"({_PATH})\s*({_ASSIGNS})", F._without_literals(spelled))
    if given is not None and spelled[given.end():].strip():
        return f"{spelled};", spelled[: given.end(1)].strip()
    opened = re.match(r"\(", spelled)
    if opened is not None:
        shut = F._closing_paren(F._without_literals(spelled), 0)
        inner = _changed(spelled[1: shut], F)
        after = re.match(rf"\s*({_ASSIGNS})", spelled[shut + 1:]) if inner else None
        if after is not None:
            return f"{inner[0]} {inner[1]} {spelled[shut + 1:].strip()};", inner[1]
    return None


def _answers_the_place(change: str, place: str, text: str, at: int, F) -> bool:
    """Whether what the change answers is the object it changed."""

    kind = _plain_type(F._deduced_type(place, text, at))
    if not kind:
        return False
    if "*" in kind or _is_a_number(kind, F):
        return True
    owner = kind.split("<")[0].strip()
    head = next(F._heads_of(text, owner), None)
    if head is None:
        return False
    sign = re.match(rf"\s*(?:(\+\+|--)|{_PATH}\s*({_ASSIGNS}))", change)
    symbol = sign.group(1) or sign.group(2)
    bare = F._without_literals(text)
    inside = bare[head.end(): F._matching(bare, head.end() - 1) - 1]
    if owner in F._classes_shipped():
        return True
    for one in re.finditer(rf"\boperator\s*{re.escape(symbol)}\s*\(", inside):
        shut = F._closing_paren(inside, one.end() - 1)
        opens = re.compile(r"[^;{}]*\{").match(inside, shut + 1)
        if opens is None:
            return False
        body = inside[opens.end(): F._matching(inside, opens.end() - 1)]
        if any(
            answer.strip() != "*this" for answer in re.findall(r"\breturn\b([^;]*);", body)
        ):
            return False
    return True


def _what_is_assigned_to(text: str, F) -> str:
    """`(b += 1).val();` as `b += 1; b.val();`, and `int &r = ++a;` likewise."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_REFERENCE_TO_AN_ASSIGNMENT.search(bare, at)
        if found is None:
            break
        at = found.end() - 1
        change = _changed(text[found.start(3): found.end(3)], F)
        if (
            change is None or F._depth_at(bare, found.start(2)) == 0
            or found.group(2).split()[0] in ("return", "delete")
            or not _answers_the_place(change[0], change[1], text, found.start(), F)
        ):
            continue
        text = (
            f"{text[: found.end(1)]}{change[0]} {text[found.start(2): found.end(2)]} = {change[1]};"
            f"{text[found.end():]}"
        )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _AN_ASSIGNMENT_GONE_ON_FROM.search(bare, at)
        if found is None:
            break
        at = found.end()
        shut = F._closing_paren(bare, at - 1)
        if shut < 0 or re.compile(rf"\s*(?:{_ASSIGNS}|\.|\+\+|--)").match(bare, shut + 1) is None:
            continue
        change = _changed(text[at: shut], F)
        if change is None or not _answers_the_place(change[0], change[1], text, at, F):
            continue
        text = f"{text[: found.end(1)]}{change[0]} {change[1]}{text[shut + 1:]}"
        at = found.end(1)
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_CALL_ALONE.search(bare, at)
        if found is None:
            break
        at = found.end()
        shut = F._closing_paren(bare, at - 1)
        if shut < 0 or re.compile(r"\s*;").match(bare, shut + 1) is None:
            continue
        handed = F._split_arguments(text[at: shut])
        ahead = ""
        for index, one in enumerate(handed):
            change = _changed(one, F) if re.match(rf"\s*\(?\s*{_PATH}\s*=(?!=)", one) else None
            if change is None or "[" in one.partition("=")[0] or F._deduced_type(change[1], text, at) is None:
                continue
            kind = _plain_type(F._deduced_type(change[1], text, at))
            if _is_a_number(kind, F) or not _answers_the_place(change[0], change[1], text, at, F):
                continue
            ahead += change[0] + " "
            handed[index] = change[1]
        if ahead:
            text = f"{text[: found.end(1)]}{ahead}{text[found.start(2): at]}{', '.join(handed)}{text[shut:]}"
    # `&(a = 5)` where it is a value.
    return F._map_code(text, lambda part: re.sub(
        rf"(?<=[=(,])(\s*)&\s*\(\s*({_PATH})\s*(=(?!=)[^();]*)\)", r"\1(\2 \3, &\2)", part
    ))


# -- the one a conditional chooses ------------------------------------------------


def _the_one_chosen(text: str, F) -> str:
    """`(f ? a : b) = 5;` through the address of the one chosen."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"\?").search(bare, at)
        if found is None:
            return text
        at = found.end()
        depth, opened = 0, found.start() - 1
        while opened >= 0 and bare[opened] not in ";{}":
            if bare[opened] in ")]":
                depth += 1
            elif bare[opened] in "([":
                if depth == 0:
                    break
                depth -= 1
            opened -= 1
        if opened < 0 or bare[opened] != "(" or re.search(r"[\w\])>]\s*$", bare[:opened]) and not (
            re.search(r"\b(?:return|else)\s*$", bare[:opened])
        ):
            continue
        shut = F._closing_paren(bare, opened)
        after = re.compile(rf"\s*(?:({_ASSIGNS}|\+\+|--)|(\.)\s*[A-Za-z_])").match(bare, shut + 1)
        stepped = re.search(r"(?:\+\+|--)\s*$", bare[:opened])
        if shut < 0 or after is None and stepped is None:
            continue
        inside = text[opened + 1: shut]
        arms = F._conditional_arms(inside)
        if arms is None or not all(_A_PATH.fullmatch(_bare(one, F)) for one in arms):
            continue
        asked = inside[: F._without_literals(inside).index("?")]
        kinds = {_plain_type(F._deduced_type(_bare(one, F), text, opened)) for one in arms}
        if len(kinds) != 1 or not next(iter(kinds)):
            continue
        kind = kinds.pop()
        one = f"({asked.strip()} ? &{_bare(arms[0], F)} : &{_bare(arms[1], F)})"
        called = after is not None and after.group(2) is not None
        if F._statement_holding(bare, opened + 1) is not None:
            # Named first, where a statement can be.
            begins = F._statement_start(text, opened)
            name = f"__py2bin_chosen_{opened}"
            text = (
                f"{text[:begins]} {kind} *{name} = {one}; {text[begins: opened]}"
                f"{name + '->' if called else f'(*{name})'}"
                f"{text[after.end(2) if called else shut + 1:]}"
            )
            at = begins
            continue
        if called:
            continue
        text = f"{text[:opened]}(*{one}){text[shut + 1:]}"
        at = opened + len(one)


# -- one thing said in other words ---------------------------------------------


def _exchanged(text: str, F) -> str:
    """`exchange(i, 50)` from `<utility>`, where the program has none itself."""

    if not re.search(r"(?<![\w.>])exchange\s*\(", text) or any(
        F._of_no_class(text, one.end())
        for one in re.finditer(r"[\w>&*]\s+&?\s*exchange\s*\([^()]*\)\s*\{", text)
    ):
        return text
    # `exchange(o.p, nullptr)`: of a pointer, whose type the null has not.
    emptied = started = ""
    for found in reversed(list(re.finditer(r"(?<![\w.>])exchange\s*\(", bare := F._without_literals(text)))):
        shut = F._closing_paren(bare, found.end() - 1)
        given = F._split_arguments(text[found.end(): shut]) if shut > 0 else []
        if len(given) == 2 and given[1].strip() == "nullptr":
            text = f"{text[:found.start()]}__py2bin_let_go({given[0].strip()}){text[shut + 1:]}"
            emptied = (
                "template<typename __T> __T *__py2bin_let_go(__T *&__held) "
                "{ __T *__was = __held; __held = 0; return __was; } "
            )
        elif len(given) == 2 and re.fullmatch(r"\{\s*\}", given[1].strip()):
            text = f"{text[:found.start()]}__py2bin_emptied({given[0].strip()}){text[shut + 1:]}"
            started = (
                "template<typename __T> __T __py2bin_emptied(__T &__held) "
                "{ __T __was = __held; __held = __T(); return __was; } "
            )
    emptied += started
    first = re.search(r"(?m)^", text).start()
    return (
        f"{text[:first]}{emptied}template<typename __T, typename __U> __T exchange(__T &__held, __U __now) "
        f"{{ __T __was = __held; __held = __now; return __was; }}\n{text[first:]}"
    )


def _named_by_their_parts(text: str, F) -> str:
    """`auto &[a, b] = pair;` as a reference to each part, and its uses as
    the part: `swap(a, b)` then says what it swaps."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(
            r"(?<=[;{}])(\s*)(?:const\s+)?auto\s*&\s*\[([\w\s,]+)\]\s*(?:=\s*([A-Za-z_]\w*)\s*|\{\s*([A-Za-z_]\w*)\s*\})\s*;"
        ).search(bare, at)
        if found is None:
            return text
        at = found.end()
        given = found.group(3) or found.group(4)
        reading = _Braces(text, F)
        from .cpp_spelled_out import _type_parts

        name, held = _type_parts(reading.known(reading.kind_of(given, found.start()) or ""))
        names = [one.strip() for one in found.group(2).split(",")]
        if name == "pair":
            parts = [f"{given}.first", f"{given}.second"]
            kinds = held
        elif name == "array":
            parts = [f"{given}[{index}]" for index in range(len(names))]
            kinds = held[:1] * len(names)
        else:
            continue
        if len(parts) != len(names) or len(kinds) != len(names):
            continue
        made = " ".join(f"{kind} &{one} = {part};" for kind, one, part in zip(kinds, names, parts))
        text = f"{text[:found.end(1)]}{made}{text[found.end():]}"


def _casts_to_references(text: str, F) -> str:
    """`dynamic_cast<X &>(r)` through the pointer, throwing where that is null."""

    pattern = re.compile(r"\bdynamic_cast\s*<\s*((?:const\s+)?[A-Za-z_]\w*)\s*&\s*>\s*(\()")
    if pattern.search(F._without_literals(text)) is None:
        return text
    at = 0
    while True:
        bare = F._without_literals(text)
        found = pattern.search(bare, at)
        if found is None:
            break
        shut = F._closing_paren(bare, found.start(2))
        kind = found.group(1)
        plain = re.sub(r"\bconst\s+", "", kind)
        made = f"(*__py2bin_must<{plain}>(dynamic_cast<{plain} *>(&({text[found.end(): shut].strip()}))))"
        text = f"{text[:found.start()]}{made}{text[shut + 1:]}"
        at = found.start() + 2
    thrown = "bad_cast()" if re.search(r"\bclass bad_cast\b", text) else "0"
    where = _before_the_first_use(text, "__py2bin_must<", F)
    return (
        f"{text[:where]}\ntemplate<typename __T> __T *__py2bin_must(__T *__held) "
        f"{{ if (!__held) {{ throw {thrown}; }} return __held; }}\n{text[where:]}"
    )


def _before_the_first_use(text: str, name: str, F) -> int:
    """In front of whatever at file scope uses `name` first."""

    bare = F._without_literals(text)
    depth, last = 0, 0
    for index in range(bare.index(name)):
        if bare[index] == "{":
            depth += 1
        elif bare[index] == "}":
            depth -= 1
            if depth == 0:
                last = index + 1
        elif bare[index] == ";" and depth == 0:
            last = index + 1
    return last if not re.match(r"\s*;", bare[last:]) else bare.index(";", last) + 1


def _made_only_sometimes(ahead: str) -> bool:
    """Whether what follows this much of a statement may not be reached.

    `b ? new A("x") : new A(s + "y")` makes one of the two, and made in front
    of the statement both were.
    """

    return re.search(r"\?|&&|\|\|", ahead) is not None or re.match(
        r"\s*(?:if|else|for|while|do|switch|case|default)\b", ahead
    ) is not None


def _news_apart(text: str, F) -> str:
    """`new A(new B(4))` with the inner one made first, and named.

    Not one that is an arm of a conditional, or right of an `&&`.
    """

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(
            r"(?<!\w)new\s+([A-Za-z_]\w*(?:\s*<[^;{}()]*>)?)\s*(\()"
        ).search(bare, at)
        if found is None:
            return text
        at = found.end()
        ahead = bare[max(0, found.start() - 200): found.start()]
        shut = F._closing_paren(bare, found.start(2))
        outer = re.search(r"(?<!\w)new\s+[A-Za-z_]\w*(?:\s*<[^;{}()]*>)?\s*\([^;{}]*$", ahead)
        if outer is None and re.fullmatch(r"\s*\*\s*\w+\s*", bare[found.end(): shut]):
            # `return unique_ptr<B>(new B(*this));`
            outer = re.search(r"\(\s*$", ahead)
        if shut < 0 or outer is None:
            continue
        begins = F._statement_holding(bare, found.start())
        if begins is None or _made_only_sometimes(bare[begins: found.start()]):
            continue
        name = f"__py2bin_inner_{found.start()}"
        text = (
            f"{text[:begins]} {found.group(1)} *{name} = {text[found.start(): shut + 1]};"
            f"{text[begins: found.start()]}{name}{text[shut + 1:]}"
        )
        at = begins


def _functions_as_lambdas(text: str, F) -> str:
    """`each(v, bump)` as `each(v, [](int &x) { bump(x); })`, where `bump`
    takes a reference and `each` is a template: what it is called with is
    then written where the call is read."""

    bare = F._without_literals(text)
    takes = {}
    for one in re.finditer(
        rf"(?m)(?:^|(?<=[;}}]))\s*(?:static\s+|inline\s+)*([A-Za-z_][\w\s]*[\s*&]+)([A-Za-z_]\w*)\s*\(([^;{{}}()]*&[^;{{}}()]*)\)\s*\{{",
        bare,
    ):
        if "template" in one.group(1) or one.group(2) in ("main",) or one.group(1).split()[0] in ("return", "else"):
            continue
        takes.setdefault(one.group(2), []).append((one.group(1).strip(), one.group(3)))
    shapes = set(re.findall(
        r"\btemplate\s*<[^;{}()]*>\s*(?:static\s+|inline\s+)*[A-Za-z_][\w\s*&<>,]*?([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{", bare
    ))
    at = 0
    while takes:
        found = re.compile(
            rf"(?<=[(,])\s*&?({'|'.join(map(re.escape, takes))})\s*(?=[,)])"
        ).search(bare, at)
        if found is None:
            break
        at = found.end()
        known = takes[found.group(1)]
        depth, opened = 0, found.start() - 1
        while opened >= 0 and bare[opened] not in ";{}":
            if bare[opened] in ")]":
                depth += 1
            elif bare[opened] in "([":
                if depth == 0:
                    break
                depth -= 1
            opened -= 1
        called = re.search(r"([A-Za-z_]\w*)\s*$", bare[:max(opened, 0)])
        if len(known) != 1 or called is None or called.group(1) not in shapes:
            continue
        answers, written = known[0]
        names = [re.search(r"([A-Za-z_]\w*)\s*$", one) for one in F._split_arguments(written)]
        if any(one is None for one in names):
            continue
        gives = f"{found.group(1)}({', '.join(one.group(1) for one in names)})"
        body = f"{gives};" if answers == "void" else f"return {gives};"
        made = f"[]({written}) {{ {body} }}"
        begins = found.start(1) - (bare[found.start(1) - 1] == "&")
        text = f"{text[:begins]}{made}{text[found.end(1):]}"
        bare = F._without_literals(text)
        at = begins + len(made)
    return text


def _answers_as_they_are(text: str, F) -> str:
    """`decltype(auto)`: a reference where what is given is one."""

    pattern = re.compile(r"\bdecltype\s*\(\s*auto\s*\)\s*([A-Za-z_]\w*)\s*(\(|=)")
    at = 0
    while True:
        bare = F._without_literals(text)
        found = pattern.search(bare, at)
        if found is None:
            return text
        at = found.start() + 4
        if found.group(2) == "=":
            ends = bare.index(";", found.end())
            value = text[found.end(): ends].strip()
        else:
            shut = F._closing_paren(bare, found.start(2))
            opens = _where_the_body_opens(bare, shut + 1, F)
            if opens < 0:
                continue
            ends = F._matching(bare, opens)
            given = re.search(r"\breturn\b([^;]*);", bare[opens: ends])
            if given is None:
                continue
            value = text[opens + given.start(1): opens + given.end(1)].strip()
            ends = opens + given.end()
        plain = _bare(value, F)
        reaches = value.startswith("(") and _A_PATH.fullmatch(plain) is not None or (
            "[" in plain and _A_PATH.fullmatch(plain) is not None
        )
        called = re.search(r"([A-Za-z_]\w*)\s*\([^()]*\)$", plain)
        if called is not None:
            answers = {
                "&" in one for one in re.findall(
                    rf"(?<=[;{{}}:>])\s*(?:const\s+)?[A-Za-z_][\w<>, ]*?([\s*&]+){re.escape(called.group(1))}\s*\([^;{{}}()]*\)\s*(?:const\s*)?\{{",
                    bare,
                )
            }
            reaches = answers == {True}
        text = (
            f"{text[:found.start()]}auto {'&' if reaches else ''}{found.group(1)}"
            f"{text[found.end(1):]}"
        )


def _commas_ahead(text: str, F) -> str:
    """`take((a++, b));` as `a++; take(b);`."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"(?<=[;{}])\s*([A-Za-z_]\w*\s*\()\s*(\()").search(bare, at)
        if found is None:
            return text
        at = found.end()
        outer, inner = found.end(1) - 1, found.start(2)
        shut, within = F._closing_paren(bare, outer), F._closing_paren(bare, inner)
        if shut < 0 or bare[within + 1: shut].strip() or not re.match(r"\s*;", bare[shut + 1:]):
            continue
        parts = F._split_arguments(text[inner + 1: within])
        if len(parts) < 2:
            continue
        begins = found.start(1)
        first = " ".join(f"{one.strip()};" for one in parts[:-1])
        text = (
            f"{text[:begins]}{first} {text[begins: outer + 1]}{parts[-1].strip()}{text[shut:]}"
        )


def _literals_beside_strings(text: str, F) -> str:
    """`s.empty() ? "none" : s` with the literal a string as the other is."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"\?").search(bare, at)
        if found is None:
            return text
        at = found.end()
        depth, middle, ends = 0, -1, at
        while ends < len(bare):
            if bare[ends] in "([{":
                depth += 1
            elif bare[ends] in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and bare[ends] in ",;?":
                break
            elif depth == 0 and bare[ends] == ":" and "::" not in bare[ends - 1: ends + 2]:
                if middle >= 0:
                    break
                middle = ends
            ends += 1
        if middle < 0 or bare[ends: ends + 1] == "?":
            continue
        arms = [(at, middle), (middle + 1, ends)]
        said = [re.fullmatch(r'\s*"(?:[^"\\]|\\.)*"\s*', text[a:b]) is not None for a, b in arms]
        if said[0] == said[1]:
            continue
        begins, stops = arms[said.index(True)]
        other = text[slice(*arms[said.index(False)])].strip()
        kind = _plain_type(_Braces(text, F).kind_of(other, found.start()))
        if kind != "string":
            continue
        text = f"{text[:begins]} string({text[begins: stops].strip()}) {text[stops:]}"


def _members_inside(text: str, F) -> str:
    """A class template's member, defined after the class, in its place there."""

    head = re.compile(
        r"(?<!\w)([A-Za-z_]\w*)\s*<([\w\s,]*)>\s*::\s*"
        r"([A-Za-z_]\w*|operator\s*[^\s\w(]+|operator\s*\(\s*\))\s*(\()"
    )
    at = 0
    while True:
        bare = F._without_literals(text)
        found = head.search(bare, at)
        if found is None:
            return text
        at = found.end()
        begins_at = max(bare.rfind(one, 0, found.start()) for one in ";{}") + 1
        ahead_of = re.compile(r"\s*template\s*<[^;{}()<>]*>\s*[A-Za-z_]").match(bare, begins_at)
        if ahead_of is None or ahead_of.end() > found.start() or "(" in bare[begins_at: found.start()]:
            continue
        begins_at = ahead_of.start() + len(bare[begins_at:]) - len(bare[begins_at:].lstrip())
        shut = F._closing_paren(bare, found.start(4))
        opens = _where_the_body_opens(bare, shut + 1, F) if shut >= 0 else -1
        owner = F._class_body_of(text, found.group(1))
        if opens < 0 or owner is None or owner.start() > begins_at:
            continue
        ends = F._matching(bare, opens)
        ahead = re.search(r"\btemplate\s*<([^;{}()<>]*)>\s*$", bare[max(0, owner.start() - 200): owner.start()])
        if ahead is None:
            continue
        names = [one.split()[-1] for one in ahead.group(1).partition("=")[0].split(",")]
        given = [one.strip() for one in found.group(2).split(",")]
        if len(names) != len(given):
            continue
        inside_from = owner.end()
        inside_to = F._matching(bare, owner.end() - 1) - 1
        level = F._at_its_own_level(bare[inside_from: inside_to])
        parameters = text[found.end(): shut]
        count = len(F._split_arguments(parameters))
        places = []
        for one in re.finditer(rf"(?<![\w~]){re.escape(found.group(3))}\s*(\()", level):
            closing = F._closing_paren(level, one.start(1))
            quiet = re.compile(r"\s*((?:const|noexcept|override|final)\b\s*)*;").match(level, closing + 1)
            if quiet is not None and len(F._split_arguments(
                text[inside_from + one.end(): inside_from + closing]
            )) == count and ("const" in quiet.group()) == ("const" in bare[shut + 1: opens].split(":")[0]):
                places.append((inside_from + quiet.end() - 1, inside_from + one.end(), inside_from + closing))
        if len(places) != 1:
            continue
        means = dict(zip(given, names))
        body = re.sub(r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()), text[opens: ends])
        said = re.sub(r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()), parameters)
        after, begins, closing = places[0]
        text = (
            f"{text[:begins]}{_with_what_was_given(text[begins: closing], said, F)}"
            f"{text[closing: after]} {body}{text[after + 1: begins_at]}{text[ends:]}"
        )
        at = after


def _with_what_was_given(first: str, second: str, F) -> str:
    """The definition's parameters, with the values the declaration gave."""

    out = []
    for one, other in zip(F._split_arguments(first), F._split_arguments(second)):
        _said, equals, value = one.partition("=")
        out.append(f"{other.strip()} = {value.strip()}" if equals else other.strip())
    return ", ".join(out)


def _parameters_as_casts(text: str, F) -> str:
    """`U(x)`, where a template takes `U`, as the cast it is of a number."""

    bare = F._without_literals(text)
    edits = []
    for head in re.finditer(r"\btemplate\s*<([^;{}()<>]*)>", bare):
        names = [
            one.split()[-1] for one in head.group(1).split(",")
            if re.match(r"\s*(?:class|typename)\s+\w+\s*$", one)
        ]
        opens = bare.find("{", head.end())
        stops = bare.find(";", head.end())
        if not names or opens < 0 or 0 <= stops < opens:
            continue
        ends = F._matching(bare, opens)
        for one in re.compile(rf"(?<![\w.>:~])({'|'.join(map(re.escape, names))})\s*(\()").finditer(bare, opens, ends):
            shut = F._closing_paren(bare, one.start(2))
            inside = text[one.end(): shut].strip()
            if inside.endswith("...") or "__" in inside:
                continue  # in py2bin's own headers, of a class as much as a number
            if shut < 0 or not inside or len(F._split_arguments(inside)) != 1 or re.search(
                r"\bnew\s*$|\boperator\s*$", bare[: one.start()][-20:]
            ) or F._ends_with_a_place(bare[: one.start()].rstrip()):
                continue
            edits.append((one.start(), one.end(), f"({one.group(1)})("))
    for begins, ends, made in sorted(set(edits), reverse=True):
        text = f"{text[:begins]}{made}{text[ends:]}"
    return text


def _parameters_in_order(listed: str, F) -> "list[str] | None":
    names = []
    for one in F._split_arguments(listed) if listed.strip() else ():
        named = re.search(r"[\w>*&]\s*(?<!\w)([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*$", one.partition("=")[0])
        if named is None or named.group(1) in F._ARITHMETIC_WORDS:
            return None
        names.append(named.group(1))
    return names


def _own_by_name(text: str, F) -> str:
    """`b.B::g()`: the method `B` wrote, whatever `b` overrides it with."""

    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(
            r"(?<=[\w)\]])\s*(\.|->)\s*([A-Za-z_]\w*)\s*::\s*([A-Za-z_]\w*)\s*(?=\()"
        ).search(bare, at)
        if found is None:
            return text
        at = found.end()
        owner, method = found.group(2), found.group(3)
        head = F._class_body_of(text, owner)
        if head is None:
            continue
        named = f"__py2bin_own_{method}"
        ends = F._matching(bare, head.end() - 1) - 1
        inside = bare[head.end(): ends]
        if named not in inside:
            level = F._at_its_own_level(inside)
            made, moved = [], []
            for one in re.finditer(
                rf"(?<=[;{{}}:])(\s*(?:virtual\s+)?)([A-Za-z_][\w\s*&<>,]*?[\s*&>])({re.escape(method)})\s*(\()", ";" + level
            ):
                begins = head.end() + one.start(2) - 1
                shut = F._closing_paren(bare, head.end() + one.start(4) - 1)
                opens = _where_the_body_opens(bare, shut + 1, F)
                if opens < 0:
                    break
                body = text[opens: F._matching(bare, opens)]
                if re.search(r"\bstatic\b", bare[opens: opens + len(body)]):
                    # One of each, however it is called: this one calls that.
                    passed = _parameters_in_order(text[head.end() + one.start(4): shut], F)
                    if passed is None:
                        made = []
                        break
                    moved.append((opens, opens + len(body), f"{{ return {named}({', '.join(passed)}); }}"))
                quals = "const " if re.search(r"\bconst\b", bare[shut: opens]) else ""
                made.append(
                    f" {text[begins: head.end() + one.start(3) - 1]}{named}"
                    f"{text[head.end() + one.start(4) - 1: shut + 1]} {quals}"
                    f"{body}"
                )
            if not made:
                continue
            added = f" public:{''.join(made)} "
            text = f"{text[:ends]}{added}{text[ends:]}"
            for start, stop, instead in sorted(moved, reverse=True):
                text = f"{text[:start]}{instead}{text[stop:]}"
            if ends < found.start():
                shift = len(added) + sum(len(new) - stop + start for start, stop, new in moved)
                at += shift
            else:
                shift = 0
        else:
            shift = 0
        text = (
            f"{text[:found.start(1) + shift]}{found.group(1)}{named}{text[found.end() + shift:]}"
        )
        at = found.start(1) + shift


def _members_made_by_calls(text: str, F) -> str:
    """`shared_ptr<string> s{make_shared<string>("a")};` given by the
    constructors of the class, each of them that does not say otherwise."""

    shipped = F._classes_shipped()
    done: "set[str]" = set()
    while True:
        bare = F._without_literals(text)
        head = next(
            (
                one for one in F._CLASS_HEAD.finditer(bare)
                if one.group(2) not in shipped and one.group(2) not in done
                and not one.group(2).startswith("__")
            ),
            None,
        )
        if head is None:
            return text
        name = head.group(2)
        done.add(name)
        try:
            ends = F._matching(bare, head.end() - 1) - 1
        except ValueError:
            continue
        inside = bare[head.end(): ends]
        level = F._at_its_own_level(inside)
        given, edits = [], []
        for one in re.compile(
            r"(?:(?<=[;{}:])|\A)\s*(?:[A-Za-z_]\w*\s*<[^;{}()]*>|[A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*(=|\{)"
        ).finditer(level):
            begins = one.start(2)
            if one.group(2) == "=":
                stops = level.find(";", begins)
                value, after = text[head.end() + begins + 1: head.end() + stops].strip(), stops
            else:
                after = F._matching(inside, begins)
                value = text[head.end() + begins + 1: head.end() + after - 1].strip()
            if not re.match(r"\s*;", level[after:]) or not re.fullmatch(
                r"[A-Za-z_]\w*\s*<[^;{}()]*>\s*\(.*\)", value, re.S
            ):
                continue
            given.append((one.group(1), value))
            edits.append((head.end() + begins, head.end() + after, ""))
        if not given:
            continue
        built = False
        for one in re.finditer(rf"(?<![\w~.>]){re.escape(name)}\s*(\()", level):
            shut = F._closing_paren(bare, head.end() + one.start(1))
            taken = bare[head.end() + one.end(): shut]
            opens = _where_the_body_opens(bare, shut + 1, F)
            if re.match(r"\s*(?:noexcept\s*)?=", bare[shut + 1:]):
                built = built or re.match(r"\s*=\s*delete", bare[shut + 1:]) is None and not taken.strip()
                continue
            if opens < 0:
                built = None
                break
            built = True
            said = bare[shut + 1: opens]
            if re.match(rf"\s*(?:noexcept\s*)?:\s*{re.escape(name)}\s*[({{]", said):
                continue  # another of them gives it
            more = ", ".join(
                f"{member}({value})" for member, value in given
                if not re.search(rf"[:,]\s*{member}\s*[({{]", said)
            )
            if more:
                edits.append((opens, opens, f"{', ' if ':' in said else ' : '}{more} "))
        if built is None:
            continue
        if not built:
            edits.append((ends, ends, " public: {}() : {} {{}} ".format(
                name, ", ".join(f"{member}({value})" for member, value in given)
            )))
        for begins, stops, made in sorted(edits, reverse=True):
            text = f"{text[:begins]}{made}{text[stops:]}"
