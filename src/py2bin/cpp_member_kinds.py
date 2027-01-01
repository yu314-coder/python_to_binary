"""Members and templates said where the passes read them.

For a program read a second time:

    class D { template<class T> struct M : C { ... }; };   `M`, and the `C` it
                                                needs, in front of `D`
    template<class U> friend bool same(...);    nothing: what a friend may see
                                                is not checked here
    template<class T, enable_if_t<C, int> = 0> R f(T);
                                                typename enable_if<C, R>::type f(T)
    template<class... T> constexpr bool all = (is_same_v<T, int> && ...);
                                                the value, where it is used
    using reference = T &;                      nothing, where none asks for it
    static_cast<string>(n), of an `operator string`     `n.py2bin_as_string()`, which
                                                is what the operator answers
    all.push_back(Star{}), of a `vector<Shown>` with `template<class T> Shown(T v)`
                                                `all.push_back(Shown(Star{}))`
"""

from __future__ import annotations

import re

from . import cpp_built_from_anything
from .cpp_shapes import _family_of

_A_NAME = r"[A-Za-z_]\w*"


def placed(text: str, F) -> str:
    text = _friends_unsaid(text, F)
    text = _primaries_written(text, F)
    text = _constants_held(text, F)
    text = _own_name_in_nested(text, F)
    text = _nested_templates_ahead(text, F)
    text = _guards_in_front(text, F)
    text = _packs_as_values(text, F)
    text = _conversions_named(text, F)
    text = _held_by_any(text, F)
    return _unasked_aliases(text, F)


_A_TEMPLATE = re.compile(r"(?<![\w$])template\s*<")


def _heads(bare: str, F, at: int = 0):
    """Every `template<...>` as where it begins, opens and ends."""

    for head in _A_TEMPLATE.finditer(bare, at):
        shut = F._closing_angle(bare, head.end() - 1)
        if shut >= 0:
            yield head.start(), head.end(), shut + 1


def _without(text: str, begins: int, ends: int) -> str:
    return text[:begins] + "\n" * text.count("\n", begins, ends) + text[ends:]


def _friends_unsaid(text: str, F) -> str:
    bare = F._without_literals(text)
    if "friend" not in bare:
        return text
    for begins, _opens, ends in reversed(list(_heads(bare, F))):
        said = re.compile(r"\s*friend\b[^;{}]*;").match(bare, ends)
        if said is not None:
            text = _without(text, begins, said.end())
    return text


_ONLY_NAMED = re.compile(rf"\s*(?:struct|class)\s+({_A_NAME})\s*;")


def _primaries_written(text: str, F) -> str:
    """`template<class L> struct Front;` beside its partial forms: empty.

    A program that is accepted never makes one, so what it holds is not seen.
    """

    bare = F._without_literals(text)
    for _begins, _opens, ends in reversed(list(_heads(bare, F))):
        only = _ONLY_NAMED.match(bare, ends)
        if only is None:
            continue
        name = only.group(1)
        if re.search(rf"\b(?:struct|class)\s+{name}\s*(?:final\s*)?[:{{]", bare) or not re.search(
            rf"\b(?:struct|class)\s+{name}\s*<", bare
        ):
            continue
        text = f"{text[: only.end() - 1]} {{}}{text[only.end() - 1:]}"
    return text


_A_CONSTANT_BASE = re.compile(r"\s*:\s*(?:public\s+)?integral_constant\s*<")


def _constants_held(text: str, F) -> str:
    """`struct Of<T, L<T, R...>> : integral_constant<int, 0> {};` holding it."""

    if "integral_constant" not in text:
        return text
    bare = F._without_literals(text)
    for _begins, _opens, ends in reversed(list(_heads(bare, F))):
        named = re.compile(rf"\s*(?:struct|class)\s+{_A_NAME}\s*(<)?").match(bare, ends)
        if named is None:
            continue
        shut = F._closing_angle(bare, named.start(1)) + 1 if named.group(1) else named.end()
        based = _A_CONSTANT_BASE.match(bare, shut) if shut else None
        closed = F._closing_angle(bare, based.end() - 1) if based is not None else -1
        empty = re.compile(r"\s*\{\s*\}").match(bare, closed + 1) if closed > 0 else None
        if empty is None:
            continue
        kind, _comma, value = text[based.end(): closed].partition(",")
        if re.fullmatch(r"\s*(?:bool|int|long|size_t|unsigned)\s*", kind) is None:
            continue
        text = (
            f"{text[:shut]} {{ static constexpr {kind.strip()} value = {value.strip()}; }}"
            f"{text[empty.end():]}"
        )
    return text


def _own_name_in_nested(text: str, F) -> str:
    """`Ring` in a class written inside `template<class T> class Ring`."""

    bare = F._without_literals(text)
    edits: "list[tuple[int, int, str]]" = []
    for begins, opens, ends in _heads(bare, F):
        head = F._CLASS_HEAD.match(bare, ends + len(re.match(r"\s*", bare[ends:]).group()))
        if head is None or F._depth_at(bare, begins) != 0:
            continue
        parameters = F._template_parameters(bare[opens: ends - 1])
        if not parameters or any(is_pack or not name for name, _is_type, is_pack in parameters):
            continue
        name = head.group(2)
        spelled = f"{name}<{', '.join(one[0] for one in parameters)}>"
        closed = F._matching(bare, head.end() - 1)
        at = head.end()
        while True:
            inner = F._CLASS_HEAD.search(bare, at, closed)
            if inner is None:
                break
            at = F._matching(bare, inner.end() - 1)
            if inner.group(2) == name:
                continue
            edits += [
                (use.start(), use.end(), spelled)
                for use in re.finditer(
                    rf"(?<![\w.>:~]){name}(?=\s*[*&]|\s+{_A_NAME}\s*[;,)=])", bare[:at]
                )
                if use.start() >= inner.end()
            ]
    for begins, ends, spelled in sorted(set(edits), reverse=True):
        text = text[:begins] + spelled + text[ends:]
    return text


def _nested_templates_ahead(text: str, F) -> str:
    """A class's own class templates in front of it, with what they name."""

    tried: "set[tuple[str, str]]" = set()
    while True:
        bare = F._without_literals(text)
        for begins, _opens, ends in _heads(bare, F):
            head = F._CLASS_HEAD.match(bare, ends + len(re.match(r"\s*", bare[ends:]).group()))
            if head is None:
                continue
            owner = F._enclosing_class(text, begins)
            if owner and (owner, head.group(2)) not in tried:
                tried.add((owner, head.group(2)))
                moved = _one_ahead(text, bare, owner, head.group(2), F)
                if moved is not None:
                    text = moved
                    break
        else:
            return text


def _one_ahead(text: str, bare: str, owner: str, wanted: str, F) -> "str | None":
    outer = next(F._heads_of(bare, owner), None)
    if outer is None or F._depth_at(bare, outer.start()) != 0 or re.search(
        r"\btemplate\s*<[^;{}]*>\s*$", bare[max(0, outer.start() - 300): outer.start()]
    ):
        return None
    opened, closed = outer.end(), F._matching(bare, outer.end() - 1) - 1
    # Each class written directly in it: where, and its template's head too.
    inner: "dict[str, tuple[int, int]]" = {}
    at = opened
    while True:
        head = F._CLASS_HEAD.search(bare, at, closed)
        if head is None:
            break
        at = F._matching(bare, head.end() - 1)
        if F._enclosing_class(text, head.start()) != owner:
            continue
        begins = head.start()
        for from_, _opens, to in _heads(bare[:begins], F, opened):
            if not bare[to:begins].strip():
                begins = from_
        after = re.compile(r"\s*;").match(bare, at)
        if after is not None and head.group(2) not in inner:
            inner[head.group(2)] = (begins, after.end())
            at = after.end()
    if wanted not in inner:
        return None
    going, waiting = set(), [wanted]
    while waiting:
        name = waiting.pop()
        if name not in going:
            going.add(name)
            words = set(re.findall(_A_NAME, bare[slice(*inner[name])]))
            waiting += [other for other in inner if other in words]
    pieces = sorted(inner[name] for name in going)
    words = set(re.findall(_A_NAME, " ".join(bare[a:b] for a, b in pieces)))
    left = bare[opened:closed]
    for begins, ends in reversed(pieces):
        left = left[: begins - opened] + left[ends - opened:]
    left = re.sub(r"\btemplate\s*<[^;{}()]*?>(?=\s*[\w~])", " ", left)
    # What the class itself gives a name to without an object of it.
    shared = set(re.findall(
        rf"\b(?:using|enum(?:\s+class|\s+struct)?|struct|class)\s+({_A_NAME})", left
    )) | {
        found.group(1) for found in re.finditer(
            rf"\b(?:static|typedef|enum)\b[^;{{}}()]*?({_A_NAME})\s*[;=(\[{{]", left
        )
    } | {
        name for found in re.finditer(r"\benum\b[^;{}]*\{([^{}]*)\}", left)
        for name in re.findall(_A_NAME, found.group(1))
    }
    if words & (shared | {owner}):
        return None
    # A class of the same name elsewhere is another class.
    elsewhere = bare[: outer.start()] + bare[closed:]
    for name in going:
        if re.search(rf"(?<!::)(?<!:: )(?<![\w.>]){name}\b", re.sub(
            rf"\b{owner}\s*::\s*{name}\b", "", elsewhere
        )) and re.search(rf"\b(?:struct|class|union|enum|using)\s+{name}\b", elsewhere):
            return None
    ahead = "\n".join(text[a:b] for a, b in pieces)
    for begins, ends in reversed(pieces):
        text = _without(text, begins, ends)
    text = text[: outer.start()] + ahead + "\n" + text[outer.start():]
    return F._map_code(text, lambda part: re.sub(
        rf"(?<![\w.>])(?:typename\s+)?{owner}\s*::\s*(?:template\s+)?({'|'.join(going)})\b", r"\1", part
    ))


_A_GUARD = re.compile(
    rf"(?:(?:typename|class)\s*(?:{_A_NAME}\s*)?=\s*)?(?:typename\s+)?enable_if(_t)?\s*<"
)
_A_FUNCTION_NAMED = re.compile(rf"\s*([^;{{}}()=]*?[\s*&])({_A_NAME})\s*\(")


def _guards_in_front(text: str, F) -> str:
    """The question a template's last parameter asks, asked by its answer."""

    if "enable_if" not in text:
        return text
    at = 0
    while True:
        bare = F._without_literals(text)
        for begins, opens, ends in _heads(bare, F, at):
            at = opens
            if F._depth_at(bare, begins) != 0:
                continue
            named = _A_FUNCTION_NAMED.match(bare, ends)
            if named is None:
                continue
            shut = F._closing_paren(bare, named.end() - 1)
            returns = named.group(1).strip()
            guard = None
            given = [one.strip() for one in F._split_template_arguments(text[opens: ends - 1])]
            tail = re.compile(r"\s*(?:->\s*([^;{}]+?)\s*)?\{").match(bare, shut + 1)
            if shut < 0 or tail is None:
                continue
            finish = tail.end() - 1
            read = _guard_of(given[-1], F) if len(given) > 1 else None
            if read is not None:
                if re.search(r"\bauto\b", returns) or re.search(r"\b(?:static|inline|constexpr)\b", returns):
                    returns = re.sub(r"\b(?:static|inline|constexpr)\b\s*", "", returns)
                if tail.group(1):
                    returns = tail.group(1)
                if re.search(r"\bauto\b", returns):
                    continue
                guard, given = (read[0], returns), given[:-1]
            else:
                asked = tail.group(1) if tail.group(1) else re.sub(
                    r"\b(?:static|inline|constexpr)\b\s*", "", returns
                )
                read = _guard_of(asked, F, whole=True)
                if read is None or (not tail.group(1) and asked == returns and not
                                    re.match(r"enable_if_t\b", asked) and read[2]):
                    continue
                guard = read[:2]
            condition, answer = guard
            taken = set()
            for one in F._split_arguments(bare[named.end(): shut]):
                last = re.search(
                    rf"(?:[*&]|[\w>]\s)\s*({_A_NAME})\s*$", re.sub(r"\bconst\b", "", one.split("=")[0])
                )
                if last is not None:
                    taken.add(last.group(1))
            if taken & set(re.findall(_A_NAME, condition)):
                continue
            text = (
                f"{text[:begins]}template<{', '.join(given)}> typename enable_if<{condition}, {answer}>::type "
                f"{named.group(2)}({text[named.end(): shut]}) {text[finish:]}"
            )
            break
        else:
            return text


def _guard_of(spelled: str, F, whole: bool = False) -> "tuple[str, str, bool] | None":
    """The condition and the type of an `enable_if`, and whether both were said."""

    head = _A_GUARD.match(spelled)
    if head is None:
        return None
    shut = F._closing_angle(spelled, head.end() - 1)
    if shut < 0:
        return None
    rest = spelled[shut + 1:].strip()
    if head.group(1) is None:
        member = re.match(r"::\s*type\b", rest)
        if member is None:
            return None
        rest = rest[member.end():].strip()
    if whole and rest or not whole and rest and not re.fullmatch(rf"\*?\s*(?:{_A_NAME}\s*)?=\s*[\w]+", rest):
        return None
    parts = [one.strip() for one in F._split_template_arguments(spelled[head.end(): shut])]
    if len(parts) not in (1, 2):
        return None
    return parts[0], parts[1] if len(parts) == 2 else "void", len(parts) == 2


_A_PACK_VALUE = re.compile(
    rf"\s*(?:(?:inline|static)\s+)*constexpr\s+(?:bool|int|auto)\s+({_A_NAME})\s*=\s*([^;{{}}]*);"
)
_A_FOLD = re.compile(r"\(\s*(?:\.\.\.\s*(&&|\|\||\+|\*)\s*(.+)|(.+?)\s*(&&|\|\||\+|\*)\s*\.\.\.)\s*\)", re.S)


def _packs_as_values(text: str, F) -> str:
    """A constant folded over the types it is given, put where it is asked."""

    for begins, opens, ends in reversed(list(_heads(F._without_literals(text), F))):
        bare = F._without_literals(text)
        listed = re.fullmatch(rf"\s*(?:class|typename)\s*\.\.\.\s*({_A_NAME})\s*", bare[opens: ends - 1])
        held = _A_PACK_VALUE.match(bare, ends) if listed is not None else None
        folded = _A_FOLD.fullmatch(held.group(2).strip()) if held is not None else None
        if folded is None or F._depth_at(bare, begins) != 0:
            continue
        sign, each = folded.group(1) or folded.group(4), folded.group(2) or folded.group(3)
        if "..." in each or sign not in ("&&", "||"):
            continue
        name = held.group(1)
        changed = text[:begins] + " " * (held.end() - begins) + text[held.end():]
        bare = F._without_literals(changed)
        for use in reversed(list(re.finditer(rf"(?<![\w.>]){name}\s*<", bare))):
            shut = F._closing_angle(bare, use.end() - 1)
            inside = bare[use.end(): shut]
            if shut < 0 or "..." in inside:
                break
            parts = [
                re.sub(rf"\b{listed.group(1)}\b", lambda _one, given=given.strip(): given, each)
                for given in F._split_template_arguments(inside) if given.strip()
            ]
            joined = f" {sign} ".join(f"({one})" for one in parts) or ("true" if sign == "&&" else "false")
            changed = f"{changed[:use.start()]}((bool)({joined})){changed[shut + 1:]}"
        else:
            text = changed
    return text


_AN_ALIAS_FOR_OTHERS = re.compile(
    r"(?<![\w$])(?:using\s+(\w+)\s*=\s*[^;{}]*;|typedef\s+[^;{}()]*[\s*&](\w+)\s*;)"
)


def _unasked_aliases(text: str, F) -> str:
    """A class's name for a reference, which nothing in the program says again."""

    bare = F._without_literals(text)
    for found in reversed(list(_AN_ALIAS_FOR_OTHERS.finditer(bare))):
        name = found.group(1) or found.group(2)
        if "&" not in found.group() or F._enclosing_class(text, found.start()) is None:
            continue
        others = _AN_ALIAS_FOR_OTHERS.sub(
            lambda one: "" if name in one.groups() else one.group(), bare
        )
        if re.search(rf"(?<![\w$]){name}(?![\w$])", others) is None:
            text = _without(text, found.start(), found.end())
    return text


_A_CONVERSION = re.compile(
    rf"(?<![\w$:~])((?:explicit\s+)?)operator\s+((?:const\s+)?({_A_NAME})\s*&?)\s*\(\s*\)"
    r"(\s*(?:const\b\s*)?(?:noexcept\b\s*)?)\{"
)


def _conversions_named(text: str, F) -> str:
    """A cast to a class by a conversion operator, as a call of a member.

    The operator stays, answering what the member of the new name does, and
    a cast whose operand has a type that can be read names the member. One
    whose operand cannot be read is left as it was.
    """

    if not re.search(r"\boperator\s+(?:const\s+)?[A-Za-z_]", F._without_literals(text)):
        return text
    offers: "dict[str, set[str]]" = {}
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_CONVERSION.search(bare, at)
        if found is None:
            break
        at = found.end()
        kind, owner = found.group(3), F._enclosing_class(text, found.start())
        ahead = re.split(r"[;{}]", bare[max(0, found.start() - 300): found.start()])[-1]
        if (
            owner is None or kind == owner or "template" in ahead or "virtual" in ahead
            or kind in F._TYPE_WORDS or F._class_body_of(text, kind) is None
            or re.search(rf"\b{owner}\b", _body_of(text, bare, kind, F))
            or owner.startswith("__") or kind in offers.get(owner, ())
        ):
            continue
        shut = F._matching(bare, found.end() - 1)
        name = f"py2bin_as_{kind}"
        body = text[found.end() - 1: shut]
        said = f"{found.group(1)}operator {found.group(2)}(){found.group(4)}"
        text = (
            f"{text[:found.start()]}{found.group(2)} {name}(){found.group(4)}{body} "
            f"{said}{{ return this->{name}(); }}{text[shut:]}"
        )
        offers.setdefault(owner, set()).add(kind)
    if not offers:
        return text
    kinds = "|".join(sorted({kind for each in offers.values() for kind in each}))
    cast = re.compile(rf"(?<![\w.>:~])(?:static_cast\s*<\s*({kinds})\s*>|({kinds}))\s*\(")
    at = len(text)
    while True:
        bare = F._without_literals(text)
        found = None
        for found in cast.finditer(bare, 0, at):
            pass
        if found is None:
            return _handed_as_taken(text, offers, set(kinds.split("|")), F)
        at = found.start()
        shut = F._closing_paren(bare, found.end() - 1)
        given = text[found.end(): shut].strip() if shut > 0 else ""
        if not given or len(F._split_arguments(given)) != 1 or (
            found.group(2) and re.search(r"\b(?:operator|new)\s*$", bare[:at][-20:])
        ):
            continue
        held = re.sub(
            r"\b(?:const|volatile|struct|class)\b|&", " ", F._deduced_type(given, text, at) or ""
        ).strip()
        if (found.group(1) or found.group(2)) in _offered(held, offers, text, F):
            reached = re.fullmatch(rf"\*\s*({_A_NAME})", given)
            if reached is not None:
                given = f"{reached.group(1)}->"
            else:
                # `Foot{6}.f()` is a call on a temporary; `(Foot{6}).f()` is read
                # as a call on something with a name.
                alone = given.isidentifier() or _A_CONSTRUCTION.fullmatch(given)
                given = f"{given}." if alone else f"({given})."
            text = (
                f"{text[:at]}{given}py2bin_as_{found.group(1) or found.group(2)}()"
                f"{text[shut + 1:]}"
            )


_A_CONSTRUCTION = re.compile(rf"({_A_NAME})\s*(?:\{{[^{{}}]*\}}|\([^()]*\))")


def _handed_as_taken(text: str, offers: "dict[str, set[str]]", kinds: "set[str]", F) -> str:
    """`show(item)`, where `show` takes a `string` and an `Item` becomes one.

    Only a function there is one of, so that nothing is chosen by what it is
    given; and only a parameter that is the class or a `const &` to it, which
    are the ones a converted value can be handed to.
    """

    bare = F._without_literals(text)
    taking: "dict[str, list[str | None]]" = {}
    for name, (_returns, parameters) in F._function_definitions(text).items():
        taken = []
        for one in F._split_arguments(parameters):
            read = re.fullmatch(
                rf"\s*(const\s+)?({_A_NAME})\s*(const\b)?\s*(&?)\s*(?:{_A_NAME})?\s*(?:=.*)?", one, re.S
            )
            fits = read is not None and read.group(2) in kinds and (
                not read.group(4) or read.group(1) or read.group(3)
            )
            taken.append(read.group(2) if fits else None)
        if any(taken):
            taking[name] = taken
    edits: "list[tuple[int, int, str]]" = []
    for name, taken in taking.items():
        uses = list(re.finditer(rf"(?<![\w$.>~]){name}\s*\(", bare))
        if re.search(rf"(?<![\w$.>:~]){name}\b(?!\s*\()", bare) or any(
            F._depth_at(bare, one.start()) and one.group(1) not in ("return", "else", "do", "throw")
            for one in re.finditer(rf"([A-Za-z_]\w*|>)[\s&*]+{name}\s*\((?![^;{{}}]*\)[\w\s]*\{{)", bare)
        ):
            continue  # a variable has the name somewhere as well
        calls, bodies, methods = [], 0, set()
        for use in uses:
            shut = F._closing_paren(bare, use.end() - 1)
            if shut < 0:
                break
            if re.compile(
                r"\s*(?:(?:const|noexcept|override|final)\b\s*)*(?:->[^;{}()]*)?\{"
            ).match(bare, shut + 1):
                if F._depth_at(bare, use.start()) == 0:
                    bodies += 1
                else:
                    methods.add(F._enclosing_class(text, use.start()))
            else:
                calls.append((use.end(), shut))
        else:
            if bodies != 1:
                continue  # overloaded
            if methods:
                # Inside such a class the name is the method's.
                calls = [
                    one for one in calls
                    if methods.isdisjoint(_and_its_bases(F._enclosing_class(text, one[0]), text, F))
                ]
            for begins, shut in calls:
                at = begins
                for kind, part in zip(taken, F._split_arguments(text[begins: shut])):
                    value = part.strip()
                    first = at + len(part) - len(part.lstrip())
                    at += len(part) + 1
                    if kind is None or not value:
                        continue
                    made = _A_CONSTRUCTION.fullmatch(value)
                    held = made.group(1) if made is not None and made.group(1) in offers else re.sub(
                        r"\b(?:const|volatile|struct|class)\b|&", " ",
                        F._deduced_type(value, text, begins) or "",
                    ).strip()
                    if held != kind and kind in _offered(held, offers, text, F) and (
                        held not in _family_of(kind, set(), bare, F)
                    ):
                        reached = value if value.isidentifier() or made is not None else f"({value})"
                        edits.append((first, first + len(value), f"{reached}.py2bin_as_{kind}()"))
    last = len(text) + 1
    for begins, ends, said in sorted(edits, reverse=True):
        if ends <= last:
            text = text[:begins] + said + text[ends:]
            last = begins
    return text


def _and_its_bases(name: "str | None", text: str, F, seen=()) -> "set[str]":
    if name is None or name in seen:
        return set()
    head = F._class_body_of(text, name)
    found = {name}
    for base in F._bases_of(head) if head is not None else ():
        found |= _and_its_bases(base, text, F, (*seen, name))
    return found


def _body_of(text: str, bare: str, name: str, F) -> str:
    head = F._class_body_of(text, name)
    return bare[head.end(): F._matching(bare, head.end() - 1)]


def _offered(held: str, offers: "dict[str, set[str]]", text: str, F, seen=()) -> "set[str]":
    """The classes one of these is made into, by its operators or a base's."""

    if held in offers or not held.isidentifier() or held in seen:
        return offers.get(held, set())
    head = F._class_body_of(text, held)
    found: "set[str]" = set()
    for base in F._bases_of(head) if head is not None else ():
        found |= _offered(base, offers, text, F, (*seen, held))
    return found


_BUILDS_FROM_ANYTHING = re.compile(
    rf"\s*({_A_NAME})\s*\(\s*((?:const\s+)?({_A_NAME})\s*(?:&&?)?)\s*({_A_NAME})\s*\)\s*(?::[^;{{}}]*)?\{{"
)


def _held_by_any(text: str, F) -> str:
    """What a constructor template converts, written as the construction it is.

    `push_back(Star{})` on a vector of them, `copy[0] = Word{"z"};`, an
    element of a vector's list, and an argument of a function. What an
    `emplace_back` is given is built in its place and stays as it is: the
    constructor for its type is written out beside the template.
    """

    bare = F._without_literals(text)
    makers: "dict[str, tuple[int, int, int, str, str]]" = {}
    for begins, opens, ends in _heads(bare, F):
        built = _BUILDS_FROM_ANYTHING.match(bare, ends)
        given = re.fullmatch(rf"\s*(?:class|typename)\s+({_A_NAME})\s*", bare[opens: ends - 1])
        if built is None or given is None or built.group(3) != given.group(1):
            continue
        owner = F._enclosing_class(text, begins)
        head = F._class_body_of(text, owner) if owner == built.group(1) else None
        if head is None or owner.startswith("__") or re.search(
            r"\btemplate\s*<[^;{}]*>\s*$", bare[max(0, head.start() - 300): head.start()]
        ):
            continue
        # Two of them, told apart by what is asked of the type.
        makers[owner] = None if owner in makers else (
            begins, ends, F._matching(bare, built.end() - 1), given.group(1), built.group(2)
        )
    makers = {owner: made for owner, made in makers.items() if made is not None}
    if not makers:
        return text
    kinds = "|".join(sorted(map(re.escape, makers)))
    classes = {head.group(2) for head in F._CLASS_HEAD.finditer(bare)}

    def of_another(value: str, owner: str, at: int) -> "str | None":
        """The class of `value`, where it is one the template is for."""

        spelled = re.match(rf"({_A_NAME})\s*[({{]", value)
        held = spelled.group(1) if spelled is not None and spelled.group(1) in classes else re.sub(
            r"\b(?:const|volatile|struct|class)\b|&", " ", F._deduced_type(value, text, at) or ""
        ).strip()
        if held not in classes or held in _family_of(owner, set(), bare, F):
            return None
        return held

    def a_number(value: str, at: int) -> bool:
        """`3`, `2.5`, `'c'` and a variable of such a type."""

        held = re.sub(r"\b(?:const|volatile)\b|&", " ", F._deduced_type(value, text, at) or "").split()
        return bool(held) and "void" not in held and "auto" not in held and F._TYPE_WORDS.issuperset(held)

    edits: "list[tuple[int, int, str]]" = []
    written: "dict[str, list[str]]" = {}

    def each(begins: int, ends: int, owner: str) -> None:
        at = begins
        for part in F._split_arguments(text[begins: ends]):
            value = part.strip()
            if value and (of_another(value, owner, begins) or a_number(value, begins)):
                first = at + len(part) - len(part.lstrip())
                edits.append((first, first + len(value), f"{owner}({value})"))
            at += len(part) + 1

    for found in re.finditer(r"(?:\.|->)\s*(push_back|push_front|push|emplace_back)\s*\(", bare):
        receiver = F._receiver_before(bare, found.start())
        held = F._deduced_type(receiver, text, found.start()) or ""
        holds = re.search(rf"(?:<|__)\s*({kinds})\s*>?\s*[&*]?\s*$", held)
        shut = F._closing_paren(bare, found.end() - 1)
        if holds is None or shut < 0:
            continue
        owner = holds.group(1)
        if found.group(1) != "emplace_back":
            each(found.end(), shut, owner)
        elif len(given := F._split_arguments(text[found.end(): shut])) == 1:
            kind = of_another(given[0].strip(), owner, found.start())
            if kind is not None and "&&" not in makers[owner][4] and kind not in written.setdefault(owner, []):
                written[owner].append(kind)
    for found in re.finditer(
        rf"(?<=[;{{}}])\s*(?:const\s+)?({kinds})\s+{_A_NAME}(\s*=(?!=)\s*)([^;{{}}]*(?:\{{[^;{{}}]*\}})?)\s*;", bare
    ):
        value = text[found.start(3): found.end(3)].strip()
        if value and len(F._split_arguments(value)) == 1 and (
            of_another(value, found.group(1), found.start(3)) or a_number(value, found.start(3))
        ):
            # Copied from what the constructor makes, which C++17 makes in place.
            edits.append((found.start(2), found.end(3), f"({value})"))
    for found in re.finditer(rf"(?<=[;{{}}])\s*(?:const\s+)?({kinds})\s+{_A_NAME}\s*\[[^\[\];]*\]\s*=?\s*\{{", bare):
        each(found.end(), F._matching(bare, found.end() - 1) - 1, found.group(1))
    for name, where in cpp_built_from_anything.takes_one(bare, set(makers), F).items():
        for called in re.finditer(rf"(?<![\w:~]){re.escape(name)}\s*\(", bare):
            shut = F._closing_paren(bare, called.end() - 1)
            if shut < 0:
                continue
            at = called.end()
            for index, part in enumerate(F._split_arguments(text[called.end(): shut])):
                value = part.strip()
                if value and index in where and (
                    of_another(value, where[index], at) or a_number(value, at)
                ):
                    first = at + len(part) - len(part.lstrip())
                    edits.append((first, first + len(value), f"{where[index]}({value})"))
                at += len(part) + 1
    for found in re.finditer(rf"\bvector\s*<\s*({kinds})\s*>\s*{_A_NAME}\s*=?\s*\{{", bare):
        each(found.end(), F._matching(bare, found.end() - 1) - 1, found.group(1))
    for found in re.finditer(
        rf"(?<=[;{{}}])\s*({_A_NAME}(?:\s*\[[^\[\];]*\]|\s*\.\s*{_A_NAME})*)\s*=(?!=)\s*([^;{{}}]*(?:\{{[^;{{}}]*\}})?)\s*;", bare
    ):
        named, _open, index = found.group(1).partition("[")
        held = F._deduced_type(named if index.endswith("]") else found.group(1), text, found.start(1)) or ""
        if index.endswith("]"):
            of = re.fullmatch(rf"\s*\w+?\s*(?:__|<)\s*({kinds})\s*>?\s*&?\s*", held)
            held = of.group(1) if of is not None else ""
        held = re.sub(r"\b(?:struct|class)\b|&", " ", held).strip()
        if held in makers and all(
            re.search(rf"\b{held}\b", taken) for taken in re.findall(
                r"\boperator\s*=\s*\(([^()]*)\)", _body_of(text, bare, held, F)
            )
        ):
            each(found.start(2), found.end(2), held)
    for owner, listed in written.items():
        begins, ends, closed, parameter, _taken = makers[owner]
        copies = "".join(
            re.sub(rf"\b{parameter}\b", kind, text[ends: closed]) + "\n" for kind in listed
        )
        edits.append((begins, begins, copies))
    last = len(text) + 1
    for begins, ends, said in sorted(edits, key=lambda one: (-one[1], one[0])):
        # One inside another is that one's to hold.
        if ends <= last:
            text = text[:begins] + said + text[ends:]
            last = begins
    return F._spell_template_conversions(text)
