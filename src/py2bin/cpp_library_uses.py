"""Uses of the library's classes, said in forms the passes read.

Asked only of a program read a second time:

    unordered_map<int, list<int>::iterator> m;   the class `iterator` names
    class C { using L = list<int>; L held; };    `L` spelled out in the class
    apply(f, make_tuple(1, 2));                  f(1, 2)
    todo.emplace(d, v);                          todo.push(pair<int, int>(d, v))
    seen.insert(w);                              seen.insert(string(w)), of a
                                                 `const char *` and a set of strings
    refs.push_back({n, d});                      the struct by a name, where it
                                                 holds references
    return it->second->second;                   by a name of its type, where the
                                                 function answers an `optional`
"""

from __future__ import annotations

from . import patterns as re

_A_NAME = r"[A-Za-z_]\w*"
_A_MEMBER_TYPE = re.compile(r"\btypedef\s+([^;{}()]*?[\s*&>])\s*([A-Za-z_]\w*)\s*;")
_A_TEMPLATE = re.compile(
    r"\btemplate\s*<([^;{}()]*)>\s*(?:class|struct)\s+([A-Za-z_]\w*)\s*\{"
)
_AN_ALIAS_TEMPLATE = re.compile(
    r"\btemplate\s*<([^<>;{}()]*)>\s*using\s+([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\s*<([^;{}()]*)>\s*;"
)
#: How many times what is written may itself have to be read again.
_ROUNDS = 6


def uses_said_plainly(text: str, F) -> str:
    text = _aliases_in_their_class(text, F)
    text = _types_of_copies(text, F)
    text = _applied(text, F)
    text = _put_in_queues(text, F)
    text = _texts_as_keys(text, F)
    text = _references_pushed(text, F)
    text = _texts_thrown(text, F)
    text = _kinds_unread(text, F)
    return _answers_by_name(text, F)


def _angle_shut(bare: str, opened: int) -> int:
    """Where the `>` of the `<` at `opened` is, or -1."""

    depth = 0
    for index in range(opened, min(len(bare), opened + 2000)):
        one = bare[index]
        if one in "<([":
            depth += 1
        elif one in ")]" or one == ">" and bare[index - 1] != "-":
            depth -= 1
            if depth == 0:
                return index if one == ">" else -1
        elif one in ";{}":
            break
    return -1


def _substituted(written: str, means: "dict[str, str]") -> str:
    return re.sub(
        r"(?<![\w.])[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()), written
    )


def _names_of(listed: str, F) -> "list[str]":
    """The names a template gives its parameters, defaults left out."""

    names, depth, one = [], 0, ""
    for letter in listed + ",":
        depth += (letter == "<") - (letter == ">")
        if letter == "," and depth == 0:
            said = one.split("=")[0].split()
            names.append(said[-1] if said else "")
            one = ""
        else:
            one += letter
    return names


# -- types a class gives a name to ----------------------------------------------


def _aliases_in_their_class(text: str, F) -> str:
    """`using Order = list<int>;` in a class of the program's: `list<int>`
    wherever the class says `Order`, and wherever `C::Order` is said."""

    shipped = F._classes_shipped()
    alias = re.compile(
        r"\busing\s+([A-Za-z_]\w*)\s*=\s*([^;{}()]*>(?:\s*::\s*[A-Za-z_]\w*)?)\s*;"
        r"|\btypedef\s+([^;{}()]*>(?:\s*::\s*[A-Za-z_]\w*)?)\s*([A-Za-z_]\w*)\s*;"
    )
    done: "set[tuple[str, str]]" = set()
    while True:
        bare = F._without_literals(text)
        found = None
        for head in F._CLASS_HEAD.finditer(bare):
            owner = head.group(2)
            if owner in shipped or owner.startswith("__"):
                continue
            ends = F._matching(bare, head.end() - 1) - 1
            level = F._at_its_own_level(bare[head.end(): ends])
            for one in alias.finditer(level):
                name = one.group(1) or one.group(4)
                if (owner, name) not in done:
                    found = (owner, name, head, ends, one)
                    break
            if found is not None:
                break
        if found is None:
            return text
        owner, name, head, ends, one = found
        done.add((owner, name))
        spelled = " ".join((one.group(2) or one.group(3)).split())
        if one.start() and re.search(r">\s*$", level[: one.start()]):
            continue  # an alias template
        inside = bare[head.end(): ends]
        others = re.sub(r"\b(?:return|new|delete|else|throw|case)\b", ";", inside)
        if re.search(
            rf"[\w>&*]\s+[&*\s]*{name}\s*(?:[=;,)(\[:]|\{{)|\b(?:class|struct|enum|typename)\s+{name}\b",
            others[: one.start()] + " " * (one.end() - one.start()) + others[one.end():],
        ):
            continue  # said again in there, as something else
        begins, stops = head.end() + one.start(), head.end() + one.end()
        used = re.compile(rf"(?<![\w.>:]){name}\b(?!\s*:(?!:))")
        outside = re.compile(rf"(?:\btypename\s+)?(?<![\w.>:]){owner}\s*::\s*{name}\b")
        edits = [
            (found_at.start(), found_at.end())
            for found_at in used.finditer(bare, head.end(), ends)
            if not begins <= found_at.start() < stops
        ]
        if "template" not in bare[max(0, head.start() - 200): head.start()].rpartition(";")[2]:
            edits += [
                (found_at.start(), found_at.end()) for found_at in outside.finditer(bare)
                if not head.end() <= found_at.start() < ends
            ]
        for first, last in sorted(set(edits), reverse=True):
            text = f"{text[:first]}{spelled}{text[last:]}"


def _types_of_copies(text: str, F) -> str:
    """`list<pair<int, int>>::iterator` between a template's angles.

    The class of that name is read off the typedef `list` has for it, with
    what the copy is given in place of the parameters.
    """

    bare = F._without_literals(text)
    if re.search(r">\s*::\s*[A-Za-z_]", bare) is None:
        return text
    alike = {
        one.group(2): (_names_of(one.group(1), F), one.group(3), one.group(4))
        for one in _AN_ALIAS_TEMPLATE.finditer(bare)
    }
    held: "dict[str, tuple[list[str], dict[str, str]]]" = {}
    for one in _A_TEMPLATE.finditer(bare):
        inside = bare[one.end(): F._matching(bare, one.end() - 1) - 1]
        types = {
            each.group(2): each.group(1).strip()
            for each in _A_MEMBER_TYPE.finditer(F._at_its_own_level(inside))
        }
        if types and one.group(2) not in held:
            held[one.group(2)] = (_names_of(one.group(1), F), types)
    for name in set(re.findall(rf"\b(?:class|struct)\s+({_A_NAME})\s*<", bare)):
        # One with a form of its own for some types: which of them it is
        # decides what it answers, and that is not read here.
        held.pop(name, None)
    if not held:
        return text
    at = len(text) + 1
    named = re.compile(rf"(?:\btypename\s+)?(?<![\w.:])({_A_NAME})\s*(<)")
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.finditer(r">\s*::\s*([A-Za-z_]\w*)\b(?!\s*[(<:])", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        begun = None
        for one in named.finditer(bare, max(0, at - 600), at):
            if _angle_shut(bare, one.start(2)) == at:
                begun = one
        # An argument itself, and not what a declaration says by itself.
        if begun is None or bare[: begun.start()].rstrip()[-1:] not in ("<", ","):
            continue
        name = begun.group(1)
        given = [one.strip() for one in F._split_template_arguments(text[begun.end(): at])]
        for _again in range(3):
            if name not in alike:
                break
            names, name, wanted = alike[name]
            means = dict(zip(names, given))
            given = [_substituted(one.strip(), means) for one in F._split_template_arguments(wanted)]
        names, types = held.get(name, ([], {}))
        spelled = types.get(found.group(1))
        if spelled is None:
            continue
        means = dict(zip(names, given))
        words = set(re.findall(_A_NAME, spelled))
        if words & set(names[len(given):]) or words & set(types):
            continue  # said through a default, or through another of them
        text = f"{text[:begun.start()]}{_substituted(spelled, means)}{text[found.end():]}"


# -- calls given a tuple --------------------------------------------------------


def _applied(text: str, F) -> str:
    """`apply(f, t)` as `f` called with each thing `t` holds."""

    if re.search(r"\bclass\s+(?:tuple|pair)\s*\{", text) is None:
        return text
    at = len(text) + 1
    counter = 0
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.finditer(r"(?<![.\w>])apply\s*(\()", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        shut = F._closing_paren(bare, found.start(1))
        if shut < 0 or F._depth_at(bare, at) == 0:
            continue
        given = [one.strip() for one in F._split_arguments(text[found.end(): shut])]
        if len(given) != 2 or F._parameter_lists(text, "", "apply"):
            continue
        called, held = given
        begins = F._statement_holding(bare, at)
        ahead = bare[begins: at] if begins is not None else ""
        made = re.match(r"(make_tuple|make_pair|tie|forward_as_tuple)\s*\(", held)
        if made is not None and F._closing_paren(held, made.end() - 1) == len(held) - 1:
            inside = held[made.end(): -1]
            each = [one.strip() for one in F._split_arguments(inside)] if inside.strip() else []
            if made.group(1).startswith("make"):
                # `ref(n)` in one of these is `n` itself.
                each = [re.sub(r"\Ac?ref\s*\((.*)\)\Z", r"\1", one, flags=re.S) for one in each]
        elif re.fullmatch(rf"{_A_NAME}(?:\s*(?:\.|->)\s*{_A_NAME})*", held):
            many = _how_many_held(held, text, bare, at, F)
            if many is None:
                continue
            each = (
                [f"{held}.first", f"{held}.second"] if many == 0
                else [f"get<{index}>({held})" for index in range(many)]
            )
        else:
            continue
        first = ""
        if called.startswith("["):
            # A name for it, where nothing of the statement runs before.
            if begins is None or not re.fullmatch(
                r"\s*(?:return\b|cout\s*<<|(?:[\w\s*&:]|<[\w\s*&:,<]*>+)*(?<![=!<>])=)?\s*", ahead
            ):
                continue
            counter += 1
            name = f"__py2bin_given_each_{counter}"
            first, called = f" auto {name} = {called};", name
        elif not re.fullmatch(rf"&?\s*{_A_NAME}", called):
            continue
        else:
            called = called.lstrip("& ")
        start = begins if first else at
        text = f"{text[:start]}{first}{text[start: at]}{called}({', '.join(each)}){text[shut + 1:]}"
        at = start


def _how_many_held(name: str, text: str, bare: str, at: int, F) -> "int | None":
    """How many things the tuple of that name holds, 0 for a pair."""

    kind = re.sub(r"\bconst\b|&", " ", F._deduced_type(name, text, at) or "").strip()
    kind = _aliased(kind, bare)
    spelled = re.match(r"(tuple|pair)\s*(<)", kind)
    if spelled is not None:
        return 0 if spelled.group(1) == "pair" else len(F._split_template_arguments(kind[spelled.end(): -1]))
    if kind.startswith("pair__"):
        return 0
    if name.isidentifier():
        made = None
        for made in re.finditer(
            rf"\bauto\s*&?\s*{name}\s*=\s*(make_tuple|make_pair)\s*(\()", bare[:at]
        ):
            pass
        if made is not None:
            if made.group(1) == "make_pair":
                return 0
            shut = F._closing_paren(bare, made.start(2))
            if shut < 0 or "..." in bare[made.end(): shut]:
                return None  # a pack, which is as many as it was given
            return len(F._split_arguments(text[made.end(): shut]))
    from .cpp_variants import _Kinds

    held = _Kinds(text, F).of(name, at)
    return len(held[1]) if held is not None and held[0] == "tuple" else None


# -- a queue given what an element is made of -----------------------------------


def _put_in_queues(text: str, F) -> str:
    """`todo.emplace(d, v)` of a queue of pairs or tuples: the pair, pushed.

    Only of what the library makes out of numbers and text, where one more
    move of the element is nothing a program sees.
    """

    if re.search(r"\bclass\s+priority_queue\s*\{", text) is None:
        return text
    bare = F._without_literals(text)
    queues: "dict[str, set[str]]" = {}
    for one in re.finditer(r"(?<![\w.])(?:priority_)?queue\s*(<)", bare):
        shut = _angle_shut(bare, one.start(1))
        named = re.compile(rf"[\s&]*({_A_NAME})\s*[;({{=,)]").match(bare, shut + 1) if shut > 0 else None
        if named is not None:
            queues.setdefault(named.group(1), set()).add(" ".join(bare[one.end(): shut].split()))
    for one in reversed(list(re.finditer(rf"(?<![\w.>])({_A_NAME})\s*\.\s*(emplace)\s*(\()", bare))):
        kind = queues.get(one.group(1), set())
        shut = F._closing_paren(bare, one.start(3))
        if len(kind) != 1 or shut < 0 or "queue" not in (
            F._deduced_type(one.group(1), text, one.start()) or ""
        ):
            continue
        element = F._split_template_arguments(next(iter(kind)))[0].strip()
        whole = _aliased(element, bare)
        words = set(re.findall(_A_NAME, whole)) - {"pair", "tuple", "string"}
        given = F._split_arguments(text[one.end(): shut])
        if re.match(r"(?:pair|tuple)\s*<", whole) is None or len(given) < 2 or any(
            word not in F._TYPE_WORDS for word in words
        ):
            continue
        text = f"{text[:one.start(2)]}push({whole}({text[one.end(): shut]})){text[shut + 1:]}"
    return text


_KEYED = re.compile(r"(?<![\w.])(?:unordered_)?(?:multi)?(?:set|map)\s*(<)\s*string\s*[,>]")


def _texts_as_keys(text: str, F) -> str:
    """`seen.insert(w)` with `const char *w`: the string C++ makes of it."""

    bare = F._without_literals(text)
    names = set()
    for one in _KEYED.finditer(bare):
        shut = _angle_shut(bare, one.start(1))
        named = re.compile(rf"[\s&]*({_A_NAME})\s*[;({{=,)]").match(bare, shut + 1) if shut > 0 else None
        if named is not None:
            names.add(named.group(1))
    if not names:
        return text
    for one in reversed(list(re.finditer(
        rf"(?<![\w.>])({'|'.join(sorted(map(re.escape, names)))})\s*\.\s*(?:insert|find|count|erase|at)"
        rf"\s*\(\s*({_A_NAME})\s*\)", bare
    ))):
        owner = F._deduced_type(one.group(1), text, one.start()) or ""
        given = F._deduced_type(one.group(2), text, one.start()) or ""
        if re.search(r"(?:set|map)(?:__|\s*<\s*)string", owner) and re.fullmatch(
            r"(?:const\s+)?char\s*(?:const\s*)?\*(?:\s*const)?", given.strip()
        ):
            text = f"{text[:one.start(2)]}string({one.group(2)}){text[one.end(2):]}"
    return text


def _aliased(kind: str, bare: str) -> str:
    """A name one `using` or `typedef` of the text gives a type, as the type."""

    for _again in range(_ROUNDS):
        if not kind.isidentifier():
            break
        said = [
            (one.group(1) or one.group(2)).strip() for one in re.finditer(
                rf"\busing\s+{kind}\s*=\s*([^;{{}}]*);|\btypedef\s+([^;{{}}]*?[\s>*&]){kind}\s*;", bare
            )
        ]
        if len(said) != 1:
            break
        kind = said[0]
    return kind


def _references_pushed(text: str, F) -> str:
    """`refs.push_back({n, d});` of a struct holding an `int &`: the struct
    made by name, whose braces are read by its members, and pushed."""

    at = len(text) + 1
    counter = 0
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.finditer(
            rf"(?<=[;{{}}])\s*({_A_NAME})\s*\.\s*push_back\s*\(\s*(\{{)", bare
        ):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        shut = F._matching(bare, found.start(2))
        ended = re.compile(r"\s*\)\s*;").match(bare, shut)
        held = {
            one.group(1) for one in re.finditer(
                rf"(?<![\w.])(?:vector|deque|list)\s*<\s*({_A_NAME})\s*>\s*&?\s*{found.group(1)}\s*[;,)({{=]", bare
            )
        }
        if ended is None or len(held) != 1:
            continue
        kind = held.pop()
        head = F._class_body_of(text, kind)
        if head is None:
            continue
        level = F._at_its_own_level(bare[head.end(): F._matching(bare, head.end() - 1) - 1])
        if "(" in level or re.search(rf"[\w>]\s*&\s*{_A_NAME}\s*;", level) is None:
            continue
        counter += 1
        name = f"__py2bin_pushed_{counter}"
        text = (
            f"{text[:at]} {{ {kind} {name}{text[found.start(2): shut]}; "
            f"{found.group(1)}.push_back({name}); }}{text[ended.end():]}"
        )


# -- what an iterator reaches ---------------------------------------------------

_STANDS_ON_ONE = r"c?r?begin|c?r?end|find|lower_bound|upper_bound"
_REACHES = re.compile(r"\s*(->|\.)\s*([A-Za-z_]\w*)")


def _answers_by_name(text: str, F) -> str:
    """`return it->second->second;` from a function answering `optional<T>`:
    `const T &a = it->second->second; return optional<T>(a);`. The conversion
    is written out, since a function outside a class reads `a` as a pointer by
    the time its `return` is looked at."""

    from .cpp_spelled_out import _Braces

    answering = re.compile(r"(?<![\w.>])optional\s*(<)")
    at = 0
    while True:
        bare = F._without_literals(text)
        found = answering.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = _angle_shut(bare, found.start(1))
        head = re.compile(rf"\s*{_A_NAME}(?:\s*::\s*{_A_NAME})*\s*(\()").match(bare, shut + 1) if shut > 0 else None
        closes = F._closing_paren(bare, head.start(1)) if head is not None else -1
        opens = re.compile(r"\s*(?:const\s*)?(?:noexcept\s*)?\{").match(bare, closes + 1) if closes > 0 else None
        if opens is None:
            continue
        held = " ".join(text[found.end(): shut].split())
        ends = F._matching(bare, opens.end() - 1)
        kinds = None
        for one in reversed(list(re.compile(
            rf"(?<=[;{{}}])\s*return\s+({_A_NAME}(?:\s*(?:->|\.)\s*{_A_NAME}(?!\s*\())+)\s*;"
        ).finditer(bare, opens.end() - 1, ends))):
            if F._deduced_type(one.group(1), text, one.start()) is not None:
                continue
            kinds = kinds or _Braces(text, F)
            reached = _reached_by(one.group(1), one.start(), bare, kinds, F)
            if reached is None or reached.replace(" ", "") != held.replace(" ", ""):
                continue
            text = (
                f"{text[:one.start()]} {{ const {held} &__py2bin_reached = {one.group(1)}; "
                f"return optional<{held}>(__py2bin_reached); }}{text[one.end():]}"
            )


def _texts_thrown(text: str, F) -> str:
    """`throw E(it->second.name + " is short");` with the name said to be the
    `string` it is, which tells the constructor what it is given."""

    from .cpp_spelled_out import _Braces

    bare = F._without_literals(text)
    kinds = None
    for one in reversed(list(re.finditer(
        rf"(?<=[(])\s*({_A_NAME}\s*->(?:\s*{_A_NAME}\s*(?:->|\.))*\s*{_A_NAME})\s*(?=\+)", bare
    ))):
        begins = max(bare.rfind(sign, 0, one.start()) for sign in ";{}") + 1
        if re.compile(r"\s*throw\b").match(bare, begins) is None or (
            F._deduced_type(one.group(1), text, one.start()) is not None
        ):
            continue
        kinds = kinds or _Braces(text, F)
        if _reached_by(one.group(1), one.start(), bare, kinds, F) == "string":
            text = f"{text[:one.start(1)]}string({one.group(1)}){text[one.end(1):]}"
    return text


def _kinds_unread(text: str, F) -> str:
    """`out << a.cents / 100.0`, a number whichever class `cents` is of, said
    to be the `double` it is; and `swap(g[0], g[1])` of a row of arrays by
    the type of an element."""

    from .cpp_spelled_out import _Braces, _type_parts

    kinds = None
    bare = F._without_literals(text)
    for one in reversed(list(re.finditer(
        rf"(?<=<<)\s*({_A_NAME}(?:\s*(?:->|\.)\s*{_A_NAME})*\s*(?:->|\.)\s*({_A_NAME})\s*[-+*/]\s*\d+\.\d*)"
        rf"(?=\s*(?:<<|;))|(?<![\w.>])swap\s*\(\s*({_A_NAME})\s*\[[^\[\]();]*\]\s*,"
        rf"\s*(?:{_A_NAME})\s*\[[^\[\]();]*\]\s*\)", bare
    ))):
        if one.group(3):
            element = f"{one.group(3)}[0]"
            if F._deduced_type(element, text, one.start()) is not None:
                continue
            kinds = kinds or _Braces(text, F)
            held = _aliased(re.sub(r"\bconst\b|&", " ", kinds.kind_of(one.group(3), one.start()) or "").strip(), bare)
            if _type_parts(held)[0] not in ("array", "vector", "deque"):
                continue
            kind = _aliased(_type_parts(held)[1][0], bare)
            text = f"{text[:one.start() + 4]}<{kind}>{text[one.start() + 4:]}"
            continue
        if F._deduced_type(one.group(1), text, one.start()) is not None:
            continue
        kinds = kinds or _Braces(text, F)
        of = {
            kind for held in kinds.classes.values() for kind, name in held.members
            if name == one.group(2)
        }
        if of and all(
            word in F._TYPE_WORDS and word != "void" for kind in of for word in kind.split()
        ) and not any("long double" in kind for kind in of):
            text = f"{text[:one.start(1)]}(double)({one.group(1)}){text[one.end(1):]}"
    return text


def _reached_by(path: str, at: int, bare: str, kinds, F) -> "str | None":
    """The type of `it->second->second`, read from where `it` was found."""

    name = re.match(_A_NAME, path).group()
    last = None
    for last in re.finditer(
        rf"\bauto\s+{name}\s*=\s*({_A_NAME}(?:\s*(?:\.|->)\s*{_A_NAME})*?)\s*(?:\.|->)\s*"
        rf"(?:{_STANDS_ON_ONE})\s*\(", bare[max(0, at - 4000): at],
    ):
        pass
    if last is None:
        return None
    since = max(0, at - 4000) + last.start()
    if _block_ends(bare, since) < at:
        return None  # another's name, whose block is over
    owner = _aliased(re.sub(r"\bconst\b|&", " ", kinds.kind_of(last.group(1), since) or "").strip(), bare)
    kind = _element(owner, F)
    standing = True  # whether what is reached is stood on by an iterator
    for step in _REACHES.finditer(path[len(name):]):
        if kind is None or (step.group(1) == "->") != standing:
            return None
        kind = _aliased(kind, bare)
        given = re.fullmatch(r"pair\s*<(.*)>", kind, re.S)
        if given is None and kind in kinds.classes:
            kind = next(
                (of for of, one in kinds.classes[kind].members if one == step.group(2)), None
            )
            standing = False
            if kind is None or re.search(r"[*&\[]", kind):
                return None
            continue
        if given is None or step.group(2) not in ("first", "second"):
            return None
        parts = F._split_template_arguments(given.group(1))
        kind = re.sub(r"^const\b", "", parts[step.group(2) == "second"].strip()).strip()
        onto = re.fullmatch(r"__(?:list|tree)_iterator\s*<(.*)>", kind, re.S)
        standing = onto is not None
        if onto is not None:
            kind = onto.group(1).strip()
    return None if standing else kind


def _block_ends(bare: str, at: int) -> int:
    depth = 0
    for index in range(at, len(bare)):
        depth += (bare[index] == "{") - (bare[index] == "}")
        if depth < 0:
            return index
    return len(bare)


def _element(owner: str, F) -> "str | None":
    """What a container of that type holds: a pair, where it is a map."""

    held = re.fullmatch(rf"({_A_NAME})\s*<(.*)>", owner, re.S)
    if held is None:
        return None
    given = [one.strip() for one in F._split_template_arguments(held.group(2))]
    if held.group(1).endswith("map"):
        return f"pair<{given[0]}, {given[1]}>" if len(given) > 1 else None
    return given[0] if held.group(1) in ("list", "vector", "deque") or held.group(1).endswith("set") else None
