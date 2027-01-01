"""Functions that answer a function made of the ones they were given.

`auto compose(F f, G g) { return [=](auto x) { return g(f(x)); }; }` answers
an object whose class nothing in the program can name. It is written here as
the class template it is - a member for each thing held, and a call - and the
function as one answering a copy of it.
"""

from __future__ import annotations

from . import patterns as re

#: `template<...> auto name(`.
_ANSWERS_AUTO = re.compile(
    r"\btemplate\s*<([^<>{};]*)>\s*((?:(?:inline|constexpr|static)\s+)*)auto\s+([A-Za-z_]\w*)\s*\("
)

#: `auto name = [](`, of a lambda holding nothing.
_A_FREE_LAMBDA = re.compile(r"(?<![\w.>])(?:const\s+|constexpr\s+)*auto\s+([A-Za-z_]\w*)\s*=\s*\[\s*[=&]?\s*\]\s*\(")

_RETURNS_A_LAMBDA = re.compile(r"\breturn\s*\[([^\[\]]*)\]\s*(\()?")

_AFTER_PARAMETERS = re.compile(
    r"\s*(mutable\s*)?(?:noexcept\s*)?(?:->\s*([A-Za-z_][\w:<>,\s*&]*?)\s*)?\{"
)


def composed(text: str, F) -> str:
    return _answered_as_objects(_makers_outside(text, F), F)


def _makers_outside(text: str, F) -> str:
    """`auto twice = [](auto f) { return [f](int x) {...}; };` as a function template."""

    from .cpp_second_reading import _before_the_function

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_FREE_LAMBDA.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_paren(bare, found.end() - 1)
        opens = re.compile(r"\s*\{").match(bare, shut + 1) if shut > 0 else None
        if opens is None:
            continue
        parameters = text[found.end(): shut]
        closing = F._matching(bare, opens.end() - 1)
        ends = re.compile(r"\s*;").match(bare, closing)
        body = bare[opens.end() - 1: closing]
        if (
            ends is None or not re.search(r"\bauto\b", parameters) or "..." in parameters
            or _RETURNS_A_LAMBDA.search(body) is None
        ):
            continue
        name = found.group(1)
        begins = _before_the_function(text, F, found.start())
        after = bare[ends.end():]
        used = list(re.finditer(rf"(?<![.\w>]){re.escape(name)}\b", after))
        if any(re.match(r"\s*\(", after[one.end():]) is None for one in used):
            continue  # handed on, and not only called
        outside = f"__py2bin_makes_{name}_{at}"
        kinds: "list[str]" = []

        def kind(_found) -> str:
            kinds.append(f"__Kind{len(kinds)}")
            return kinds[-1]

        written = re.sub(r"\bauto\b", kind, parameters)
        made = (
            f"template<{', '.join('typename ' + one for one in kinds)}> auto {outside}"
            f"({written}) {text[opens.end() - 1: closing]}\n"
        )
        rest = text[ends.end():]
        for one in reversed(used):
            rest = rest[: one.start()] + outside + rest[one.end():]
        text = (
            text[:begins] + made + text[begins: found.start()]
            + "\n" * text.count("\n", found.start(), ends.end()) + rest
        )
        at = 0


def _held_types(parameters: str, F) -> "dict[str, str]":
    """What a copy of each parameter is, by its name."""

    out: "dict[str, str]" = {}
    for one in F._split_arguments(parameters):
        spelled = re.match(
            r"\s*(?:const\s+)?([A-Za-z_][\w:]*(?:\s*<.*>)?(?:\s*\*)*)\s*&{0,2}\s*([A-Za-z_]\w*)\s*$",
            one, re.S,
        )
        if spelled is not None and "auto" not in spelled.group(1).split():
            out[spelled.group(2)] = spelled.group(1).strip()
    return out


def _answered_as_objects(text: str, F) -> str:
    from .cpp_second_reading import _what_is_captured

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _ANSWERS_AUTO.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_paren(bare, found.end() - 1)
        opens = re.compile(r"\s*\{").match(bare, shut + 1) if shut > 0 else None
        if opens is None or "..." in found.group(1):
            continue
        closing = F._matching(bare, opens.end() - 1)
        answers = _RETURNS_A_LAMBDA.search(bare, opens.end(), closing)
        if answers is None or len(re.findall(r"\breturn\b", bare[opens.end(): answers.start()])):
            continue
        # The lambda itself, and nothing after it in the function.
        if answers.group(2):
            ends = F._closing_paren(bare, answers.end() - 1)
            taken = text[answers.end(): ends]
            after = ends + 1
        else:
            taken, after = "", answers.end()
        starts = _AFTER_PARAMETERS.match(bare, after)
        if starts is None or "..." in taken:
            continue
        inner = F._matching(bare, starts.end() - 1)
        if re.compile(r"\s*;\s*\}").match(bare, inner) is None:
            continue
        held = _held_types(text[found.end(): shut], F)
        for one in re.finditer(
            r"(?<=[;{}])\s*(?:const\s+)?([A-Za-z_][\w:]*(?:<[^;{}()]*>)?)\s+([A-Za-z_]\w*)\s*[=;({]",
            bare[opens.end() - 1: answers.start()],
        ):
            if one.group(1) not in ("auto", "return", "using", "typedef"):
                held[one.group(2)] = one.group(1)
                # `int c = a, b = a + 1;`: and each of the others it declares.
                first = opens.end() - 1 + one.start(2)
                ends = F._statement_end(bare, first)
                for more in F._split_arguments(bare[first: ends])[1:] if ends > 0 else []:
                    again = re.match(r"\s*([A-Za-z_]\w*)\s*(?:[=({]|$)", more)
                    if again is not None:
                        held[again.group(1)] = one.group(1)
        body = text[starts.end() - 1: inner]
        words = set(re.findall(r"(?<![\w.>])[A-Za-z_]\w*", F._without_literals(body)))
        own = {
            one.strip().split()[-1].strip("*&") for one in F._split_arguments(taken) if one.strip()
        }
        if any(
            # Declared here in a way not read above, `auto y = a * 2;`: left
            # out of what is captured, a global of that name was read.
            re.search(
                rf"(?:[\w>\]][\s*&]+|[,*&\[]\s*)(?<![\w.>]){re.escape(one)}\s*[=;,({{\[\])]",
                re.sub(
                    r"\b(?:return|else|case|throw)\b", ";", bare[opens.end() - 1: answers.start()]
                ),
            )
            for one in words - own - set(held)
        ):
            continue
        captured = _what_is_captured(
            text[answers.start(1): answers.end(1)], (set(held) & words) - own, F
        )
        if captured is None or any(value is None for _name, value in captured):
            continue  # by reference: to a parameter that is gone
        members: "list[tuple[str, str, str]]" = []
        for name, value in captured:
            source = re.fullmatch(
                r"(?:(?:std\s*::\s*)?(?:move|forward)\s*(?:<[^<>()]*>\s*)?\(\s*)?([A-Za-z_]\w*)\s*\)?", value
            )
            if source is None or source.group(1) not in held:
                break
            members.append((name, held[source.group(1)], value))
        if len(members) != len(captured):
            continue
        named = f"__py2bin_answered_{found.group(3)}_{len(re.findall('__py2bin_answered_', text))}"
        names = [name for name, _type, _pack in F._template_parameters(found.group(1))]
        # Each `auto` it takes makes the call a pattern of its own.
        kinds: "list[str]" = []

        def kind(_found) -> str:
            kinds.append(f"__Taken{len(kinds)}")
            return kinds[-1]

        takes = re.sub(r"\bauto\b", kind, taken)
        clause = f"template<{', '.join('typename ' + one for one in kinds)}> " if kinds else ""
        made = f"template<{found.group(1)}> class {named} {{ public: "
        # What is copied into it is copied once, from where it stands.
        given = [
            f"const {spelled} &__given_{name}" if value.isidentifier() and not re.search(r"[*&]|^const\b", spelled)
            else f"{spelled} __given_{name}"
            for name, spelled, value in members
        ]
        made += "".join(f"{spelled} {name}; " for name, spelled, _value in members)
        if members:
            made += (
                f"{named}({', '.join(given)}) : "
                + ", ".join(f"{name}(__given_{name})" for name, _s, _v in members) + " { } "
            )
        made += (
            f"{clause}{starts.group(2) or 'auto'} operator()({takes})"
            f"{'' if starts.group(1) else ' const'} {body} }};\n"
        )
        whole = f"{named}<{', '.join(names)}>"
        head = text[found.start(): found.end()]
        head = re.sub(r"\bauto(\s+[A-Za-z_]\w*\s*\()$", lambda one: whole + one.group(1), head)
        text = (
            text[: found.start()] + made + head + text[found.end(): answers.start()]
            + f"return {whole}({', '.join(value for _n, _s, value in members)})"
            + "\n" * text.count("\n", answers.start(), inner) + text[inner:]
        )
        at = found.start() + len(made) + len(head)
        if kinds:
            text = _called_at_once(text, found.group(3), found.start(), at, F)


def _called_at_once(text: str, name: str, first: int, after: int, F) -> str:
    """`compose(f, g)(3)`: the answer handed to a function that calls it."""

    helpers: "set[int]" = set()
    looked = len(text)
    while True:
        bare = F._without_literals(text)
        uses = [
            one for one in re.finditer(rf"(?<![.\w>:]){re.escape(name)}\s*\(", bare)
            if after < one.start() < looked
        ]
        if not uses:
            break
        found = uses[-1]
        looked = found.start()
        shut = F._closing_paren(bare, found.end() - 1)
        opens = re.compile(r"\s*\(").match(bare, shut + 1) if shut > 0 else None
        if opens is None:
            continue
        closing = F._closing_paren(bare, opens.end() - 1)
        given = text[opens.end(): closing].strip()
        many = len(F._split_arguments(given)) if given else 0
        helpers.add(many)
        text = (
            text[: found.start()] + f"__py2bin_calls_{many}(" + text[found.start(): shut + 1]
            + (", " if many else "") + given + text[closing:]
        )
    made = ""
    for many in sorted(helpers):
        if f" __py2bin_calls_{many}(__F" in text:
            continue
        kinds = ", ".join(["typename __F", *(f"typename __A{i}" for i in range(many))])
        takes = ", ".join(["__F __f", *(f"__A{i} __a{i}" for i in range(many))])
        made += (
            f"template<{kinds}> auto __py2bin_calls_{many}({takes}) "
            f"{{ return __f({', '.join(f'__a{i}' for i in range(many))}); }}\n"
        )
    return text[:first] + made + text[first:]


#: `template<class A> bool operator()(` inside a class.
_A_CALL_TEMPLATE = re.compile(
    r"\btemplate\s*<([^<>{};]*)>\s*((?:(?:inline|constexpr|static)\s+)*)"
    r"([A-Za-z_][\w:<>,\s*&]*?)\s*\boperator\s*\(\s*\)\s*\("
)


def calls_as_patterns(text: str, F) -> str:
    """A class whose call operator is a template, as a generic lambda's class is.

    The pattern goes out of the class and into the table those are kept in:
    each call on such an object writes the copy for its own types.
    """

    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_CALL_TEMPLATE.search(bare, at)
        if found is None:
            return text
        at = found.end()
        owner = F._enclosing_class(text, found.start())
        shut = F._closing_paren(bare, found.end() - 1)
        opens = re.compile(r"\s*(?:const\s*)?(?:noexcept\s*)?\{").match(bare, shut + 1) if shut > 0 else None
        if not owner or opens is None or owner in F._GENERIC_LAMBDAS:
            continue
        head = next((one for one in F._CLASS_HEAD.finditer(bare) if one.group(2) == owner), None)
        if head is None:
            continue
        inside = bare[head.end(): F._matching(bare, head.end() - 1) - 1]
        if len(re.findall(r"\boperator\s*\(\s*\)", inside)) != 1:
            continue
        closing = F._matching(bare, opens.end() - 1)
        result = found.group(3).strip()
        F._GENERIC_LAMBDAS[owner] = (
            found.group(1), text[found.end(): shut], text[opens.end() - 1: closing],
            "" if result in ("auto", "decltype(auto)") else result,
        )
        text = text[: found.start()] + "\n" * text.count("\n", found.start(), closing) + text[closing:]
        at = found.start()
