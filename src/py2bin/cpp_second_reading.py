"""What a program is rewritten to before it is read a second time.

A program the translation turns away is read again, and here a few things
are said the way the passes do read them. Nothing here is asked of a program
that was not turned away, and one turned away twice is told what it was told
the first time.

    auto f = [](auto... xs) { return (xs + ...); };     a function template
    struct U { template<class T> static T of(T a); };   the same, and `U::of`
                                                         is a call of it
"""

from __future__ import annotations

import re

from .cpp_aggregates import with_defaults
from .cpp_composed import composed
from .cpp_constant_values import Reader
from .cpp_owners import owners_of_bases
from .cpp_more_library import supplied
from .cpp_member_kinds import placed
from .cpp_member_values import in_constructors
from .cpp_library_uses import uses_said_plainly
from .cpp_logs import written_to_by_name
from .cpp_plainer import _no_statements, said_plainer
from .cpp_shapes import reshaped
from .cpp_text_joined import joined_as_text
from .cpp_variants import compared, listed_as_variants

_A_WORD = re.compile(r"[A-Za-z_]\w*")
_A_PACK_LAMBDA = re.compile(
    r"(?<![.\w>])(?:const\s+)?auto\s+([A-Za-z_]\w*)\s*=\s*\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\s*\("
)
_AN_ALIAS_OF_A_COPY = re.compile(
    r"\busing\s+([A-Za-z_]\w*)\s*=\s*([A-Za-z_][\w:]*\s*<[^;{}()]*>)\s*;"
    r"|\btypedef\s+([A-Za-z_][\w:]*\s*<[^;{}()]*>)\s*([A-Za-z_]\w*)\s*;"
)
_A_STATIC_TEMPLATE = re.compile(
    r"\btemplate\s*<([^<>{};]*)>\s*(?:(?:inline|constexpr)\s+)*static\s+"
    r"(?:(?:inline|constexpr)\s+)*([^;{}()]*?)\b([A-Za-z_]\w*)\s*\("
)


def rewritten(text: str, frontend) -> str:
    text = joined_as_text(text, frontend)
    text = with_defaults(text, frontend)
    text = in_constructors(placed(text, frontend), frontend)
    text = uses_said_plainly(text, frontend)
    text = reshaped(text, frontend)
    text = _operators_of_anything(text, frontend)
    text = _operators_held(text, frontend)
    text = _characters_as_text(text, frontend)
    text = frontend._map_code(text, lambda part: re.sub(
        r"(\bif\s+constexpr\s*\([^;{}]*?\bsizeof\s*)\(\s*([A-Za-z_]\w*)\s*\)",
        lambda one: one.group() if one.group(2) in frontend._TYPE_WORDS
        or not re.search(rf"\bauto\b[\s&*]*{one.group(2)}\b", part)
        else f"{one.group(1)}(decltype({one.group(2)}))", part,
    ))
    text = written_to_by_name(text, frontend)
    text = _streams_owned(text, frontend)
    text = listed_as_variants(compared(text, frontend), frontend)
    text = supplied(text, frontend)
    text = said_plainer(text, frontend)
    text = _ends_through_a_pointer(text, frontend)
    text = _objects_out_of_unions(text, frontend)
    text = _pointers_given_in_braces(text, frontend)
    text = _function_pointers_named(text, frontend)
    text = _fixed_keys_as_keys(text, frontend)
    text = _answers_as_spelled(text, frontend)
    text = _bound_calls_as_lambdas(text, frontend)
    text = _aliases_of_copies_as_arguments(text, frontend)
    text = owners_of_bases(text, frontend)
    text = composed(text, frontend)
    text = _pack_lambdas_as_templates(text, frontend)
    return _static_templates_outside(text, frontend)


_AN_OWNED_STREAM = re.compile(r"(?<=[;{})])(\s*)(\*\s*([A-Za-z_]\w*))\s*(<<|>>)(?!=)")


def _streams_owned(text: str, F) -> str:
    """`*out << 5;` with `unique_ptr<ostream> out`: by a name of its own."""

    bare = F._without_literals(text)
    for count, found in enumerate(reversed(list(_AN_OWNED_STREAM.finditer(bare)))):
        kind = F._deduced_type(found.group(3), text, found.start()) or ""
        if not re.match(r"(?:const\s+)?(?:unique|shared)_ptr(?:__|\b)", kind.strip()):
            continue
        ends = F._statement_end(text, found.end())
        if ends < 0 or text[ends] != ";":
            continue
        name = f"__py2bin_owned_{count}"
        text = (
            f"{text[:found.end(1)]}{{ auto &{name} = {found.group(2)}; "
            f"{name} {text[found.start(4): ends + 1]} }}{text[ends + 1:]}"
        )
    return text


def _characters_as_text(text: str, F) -> str:
    """`show(b)` with `char b[8]`, where `show` takes `const T &`: the text.

    The type C++ gives it there is an array's, which has no spelling here;
    what is done with one is what is done with a `const char *`, unless the
    template asks how large it is.
    """

    bare = F._without_literals(text)
    arrays = set(re.findall(r"\bchar\s+([A-Za-z_]\w*)\s*\[", bare))
    if not arrays:
        return text
    takes = set()
    for head in re.finditer(
        r"\btemplate\s*<[^<>{};]*>\s*[^;{}()]*?\b([A-Za-z_]\w*)\s*\(([^;{}()]*)\)\s*\{", bare
    ):
        inside = bare[head.end(): F._matching(bare, head.end() - 1)]
        if "&" in head.group(2) and "sizeof" not in inside and "[" not in head.group(2):
            takes.add(head.group(1))
    if not takes:
        return text
    names = "|".join(sorted(map(re.escape, takes)))
    for found in reversed(list(re.finditer(rf"(?<![\w>]){'(?:' + names + ')'}\s*(\()", bare))):
        shut = F._closing_paren(bare, found.start(1))
        if shut < 0:
            continue
        given = F._split_arguments(text[found.end(): shut])
        made = [
            f"(const char *){one.strip()}"
            if one.strip() in arrays and F._array_bound(one.strip(), text, found.start()) is not None
            else one
            for one in given
        ]
        if made != given:
            text = f"{text[:found.end()]}{', '.join(one.strip() for one in made)}{text[shut:]}"
    return text


_NAMED_OPERATORS = {
    "plus": "+", "minus": "-", "multiplies": "*", "divides": "/", "modulus": "%",
    "equal_to": "==", "not_equal_to": "!=", "greater": ">", "less": "<",
    "greater_equal": ">=", "less_equal": "<=", "logical_and": "&&", "logical_or": "||",
    "bit_and": "&", "bit_or": "|", "bit_xor": "^",
}


def _operators_of_anything(text: str, frontend) -> str:
    """`multiplies<>()`: of whatever two it is handed."""

    if re.search(r"#\s*include\s*<functional>|class\s+less\b", text) is None:
        return text
    return frontend._map_code(text, lambda part: re.sub(
        rf"(?<![\w.>:])({'|'.join(_NAMED_OPERATORS)})\s*<\s*>\s*(?:\(\s*\)|\{{\s*\}})",
        lambda one: "[](const auto &__a, const auto &__b) { return __a "
        f"{_NAMED_OPERATORS[one.group(1)]} __b; }}", part,
    ))


_OF_NUMBERS = re.compile(
    rf"(?:(?<=[={{(,])\s*)(?<![\w.>:])({'|'.join(_NAMED_OPERATORS)})\s*<\s*([a-z][a-z ]*)>\s*(?:\(\s*\)|\{{\s*\}})"
)


def _operators_held(text: str, F) -> str:
    """`function<int(int, int)> f = plus<int>();`, as the lambda that says it.

    Only where a `function` is what it goes into: named by the declaration
    whose value or list it stands in.
    """

    if not re.search(r"\bfunction\s*<", text):
        return text
    bare = F._without_literals(text)
    for one in reversed(list(_OF_NUMBERS.finditer(bare))):
        kind = " ".join(one.group(2).split())
        if not all(word in F._TYPE_WORDS for word in kind.split()):
            continue
        begins = _where_its_statement_begins(bare, one.start(1))
        ahead = bare[begins: one.start(1)]
        if re.match(r"\s*(?:(?:static|const)\s+)*[\w:]*\s*(?:<.*)?\bfunction\s*<", ahead, re.S) is None \
                or re.search(r"\bfunction\s*<[^;=]*>\s*&?\s*[A-Za-z_]\w*\s*[={(]", ahead) is None:
            continue
        sign = _NAMED_OPERATORS[one.group(1)]
        text = (
            f"{text[:one.start(1)]}[]({kind} __a, {kind} __b) "
            f"{{ return __a {sign} __b; }}{text[one.end():]}"
        )
    return text


def _where_its_statement_begins(bare: str, at: int) -> int:
    """Back over whole groups, and out of the braces of a list, to the `;`."""

    depth = 0
    for index in range(at - 1, max(-1, at - 4000), -1):
        if bare[index] in ")}]":
            depth += 1
        elif bare[index] in "([{":
            depth -= 1
            if depth < 0 and bare[index] == "{" and re.search(r"[)]\s*(?:const\s*)?$|\belse\s*$", bare[max(0, index - 40): index]):
                return index + 1
        elif bare[index] == ";" and depth <= 0:
            return index + 1
    return max(0, at - 4000)


def _answers_as_spelled(text: str, frontend) -> str:
    """`decltype(auto) f() { return (g); }` answers `g` itself, by reference."""

    F = frontend
    bare = F._without_literals(text)
    for head in reversed(list(re.finditer(
        r"\bdecltype\s*\(\s*auto\s*\)(\s*[A-Za-z_]\w*\s*)\(", bare
    ))):
        shut = F._closing_paren(bare, head.end() - 1)
        opens = re.compile(r"\s*(?:const\s*)?(?:noexcept\s*)?\{").match(bare, shut + 1)
        if shut < 0 or opens is None:
            continue
        inside = bare[opens.end(): F._matching(bare, opens.end() - 1) - 1]
        answers = [one.strip() for one in re.findall(r"\breturn\b([^;]*);", inside)]
        # A name in parentheses, a subscript, or what a pointer reaches is
        # the place itself; a name alone is its value.
        places = [
            bool(re.fullmatch(r"\(\s*[A-Za-z_][\w.]*(?:->\w+)*\s*\)|[A-Za-z_]\w*\s*\[[^\]]*\]|\*\s*\w+", one))
            for one in answers
        ]
        if not answers or any(places) != all(places):
            continue
        if not all(places) and any("(" in one for one in answers):
            continue  # what a call answers is that call's to say
        text = f"{text[:head.start()]}auto {'&' if all(places) else ''}{text[head.start(1):]}"
    return text


_A_BOUND_CALL = re.compile(r"(?<![.\w>:])(bind|mem_fn)\s*\(")
_A_PLACE_HELD = re.compile(r"(?:placeholders\s*::\s*)?_([1-9])$")


def _hides(receiver: str, owner: str, name: str, text: str, at: int, F) -> bool:
    """Whether what `receiver` is has a `name` of its own over `owner`'s."""

    held = F._deduced_type(receiver.lstrip("& "), text, at) or ""
    word = re.sub(r"\b(?:const|struct|class)\b|[*&]", " ", held).strip()
    if receiver == "this":
        word = F._enclosing_class(text, at) or ""
    if not word.isidentifier() or word == owner:
        return False
    head = F._class_body_of(text, word)
    if head is None:
        return False
    inside = F._at_its_own_level(
        F._without_literals(text)[head.end(): F._matching(F._without_literals(text), head.end() - 1) - 1]
    )
    return re.search(rf"[\w>*&]\s*(?<!\w){re.escape(name)}\s*\(", inside) is not None


def _bound_calls_as_lambdas(text: str, frontend) -> str:
    """`bind(scale, 2, _1)` as the lambda it stands for, and `mem_fn` too.

    What is bound is copied as the lambda is made, and what is bound through
    `ref` is not. Each parameter is of the type the function gives it.
    """

    F = frontend
    if not re.search(r"#\s*include\s*<functional>|class\s+reference_wrapper\b", text):
        return text
    text = re.sub(r"\busing\s+namespace\s+placeholders\s*;", "", text)
    at = len(text)
    while True:
        bare = F._without_literals(text)
        found = None
        for found in _A_BOUND_CALL.finditer(bare, 0, at):
            pass
        if found is None:
            return text
        at = found.start()
        shut = F._closing_paren(bare, found.end() - 1)
        if shut < 0:
            continue
        given = [one.strip() for one in F._split_arguments(text[found.end(): shut])]
        member = re.fullmatch(r"&\s*([A-Za-z_]\w*)\s*::\s*([A-Za-z_]\w*)", given[0])
        named = re.fullmatch(r"&?\s*([A-Za-z_]\w*)", given[0])
        owner, name = (
            member.groups() if member else ("", named.group(1)) if named else (None, None)
        )
        if name is None:
            continue
        lists = F._parameter_lists(text, owner, name)
        if len(lists) > 1 or (member and not lists):
            continue
        if not lists and re.search(rf"[\w>&*]\s+{name}\s*\([^;{{}}]*\)\s*\{{", bare):
            continue  # a template, or one this does not read
        taken = [
            re.sub(r"\s*([A-Za-z_]\w*)?\s*(?:=.*)?$", "", one, count=1, flags=re.S)
            if len(re.findall(r"[A-Za-z_]\w*", re.sub(r"\b(?:const|unsigned|signed|long|short)\b", " ", one))) > 1
            else one
            for one in (lists[0] if lists else [])
        ]
        captured: "list[str]" = []
        holes: "dict[int, str]" = {}
        reader = Reader(text, F)

        def handed(one: str, wanted: str) -> str:
            hole = _A_PLACE_HELD.match(one)
            if hole is not None:
                which = int(hole.group(1))
                # Two of its places may be of two types: then it is what it is.
                if holes.setdefault(which, wanted) != wanted:
                    holes[which] = "auto"
                return f"__given_{which}"
            kept = re.fullmatch(r"c?ref\s*\(\s*([A-Za-z_]\w*)\s*\)", one)
            if kept is not None:
                captured.append(f"&{kept.group(1)}")
                return kept.group(1)
            if one == "this":
                captured.append("this")
                return one
            if one.isidentifier() and one not in ("true", "false", "nullptr"):
                if F._array_bound(one, text, at) is not None:
                    one = f"&{one}[0]"
                elif reader.blocks.kind(reader.blocks.holding(
                    getattr(reader.declared(one, at), "at", at)
                )) != "file":
                    captured.append(one)
                    return one
            if F._A_LITERAL_VALUE.match(one):
                return one
            captured.append(f"__bound_{len(captured)} = {one}")
            return f"__bound_{len(captured) - 1}"

        arguments = given[1:]
        if found.group(1) == "mem_fn":
            if not member:
                continue
            arguments = [f"_{index + 1}" for index in range(len(taken) + 1)]
        if member:
            if not arguments:
                continue
            first, *arguments = arguments
            through = "."
            if first.startswith("&") and first[1:].strip().isidentifier():
                receiver = first[1:].strip()
                captured.append(f"&{receiver}")
            else:
                receiver = handed(first, f"{owner} &")
                held = F._deduced_type(first, text, at) if first != "this" else f"{owner} *"
                if "*" in (held or ""):
                    through = "->"
            called = f"{receiver}{through}{name}"
            if _hides(first, owner, name, text, at, F):
                called = f"static_cast<{owner} *>({'' if through == '->' else '&'}{receiver})->{name}"
        else:
            called = name
            if not lists:
                captured.append(name)  # an object, called
        if len(arguments) != len(taken) and lists:
            continue
        passed = [
            handed(one, taken[index] if lists else "auto")
            for index, one in enumerate(arguments)
        ]
        written = ", ".join(
            f"{holes.get(which, 'auto')} __given_{which}"
            for which in range(1, max(holes, default=0) + 1)
        )
        keeps = ", ".join(dict.fromkeys(captured))
        changing = " mutable" if any(
            not one.startswith("&") and one != "this" for one in captured
        ) else ""
        text = (
            f"{text[:at]}[{keeps}]({written}){changing} "
            f"{{ return {called}({', '.join(passed)}); }}{text[shut + 1:]}"
        )


_AN_END_ASKED = re.compile(r"\)\s*(\.|->)\s*~\s*([A-Za-z_][\w:]*(?:\s*<[^;{}()]*>)?)\s*\(\s*\)\s*;")


def _ends_through_a_pointer(text: str, frontend) -> str:
    """`get().~T();` as the same asked of a pointer with a name."""

    F = frontend
    at = len(text)
    while True:
        bare = F._without_literals(text)
        found = None
        for found in _AN_END_ASKED.finditer(bare, 0, at):
            pass
        if found is None:
            return text
        at = found.start()
        begins = max(
            (bare.rfind(one, 0, at) for one in ";{}"), default=-1
        ) + 1
        # Past what the statement hangs on: `if (on) get().~T();`.
        while True:
            ahead = re.compile(r"\s*(?:else\b|(?:if|while|for)\s*(\())?").match(bare, begins)
            if ahead.end() == begins:
                break
            begins = ahead.end()
            if ahead.group(1):
                begins = F._closing_paren(bare, begins - 1) + 1
        held = text[begins: at + 1]
        if not held.strip() or bare[begins: at + 1].count("(") != bare[begins: at + 1].count(")"):
            continue
        name = f"__py2bin_ending_{at}"
        kind = found.group(2)
        text = (
            f"{text[:begins]}{{ {kind} *{name} = {'&' if found.group(1) == '.' else ''}{held}; "
            f"{name}->~{kind}(); }}{text[found.end():]}"
        )


def _objects_out_of_unions(text: str, frontend) -> str:
    """`union { string s; int n; };` in a class, its objects given room apart.

    The program builds such a member and takes it apart itself, and reads
    only the one it built. What it can see of the room is `sizeof`, so a
    class that is asked of is left as it is.
    """

    F = frontend
    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"\bunion\s*\{").search(bare, at)
        if found is None:
            return text
        at = found.end()
        closing = F._matching(bare, at - 1)
        ends = re.compile(r"\s*;").match(bare, closing)
        owner = F._enclosing_class(text, found.start())
        if ends is None or not owner or "{" in bare[at: closing - 1]:
            continue
        objects, plain = [], []
        for one in text[at: closing - 1].split(";"):
            held = re.fullmatch(r"\s*([\w:]+(?:\s*<.*>)?)\s+([A-Za-z_]\w*)\s*", one, re.S)
            kind = held.group(1).split("<")[0].strip() if held else ""
            if held and next(F._heads_of(text, kind), None) is not None and not F._only_data(kind, text):
                objects.append(held.groups())
            elif one.strip():
                plain.append(one.strip())
        if not objects or re.search(rf"\bsizeof\s*\(?\s*{owner}\b", bare):
            continue
        names = [name for _kind, name in objects]
        head = next(F._heads_of(text, owner))
        begins, over = head.end(), F._matching(bare, head.end() - 1)
        elsewhere = bare[:head.start()] + bare[over:]
        if any(
            re.search(rf"[\w>*&]\s+[*&]?{name}\s*;", part)
            and F._enclosing_class(elsewhere, spot) for name in names
            for part, spot in (
                (one.group(), one.start())
                for one in re.finditer(rf"[\w>*&]\s+[*&]?{name}\s*;", elsewhere)
            )
        ):
            continue  # another class's member of that name is not this one
        apart = " ".join(f"{kind} {name};" for kind, name in objects)
        kept = f" union {{ {' '.join(one + ';' for one in plain)} }};" if plain else ""
        text = (
            text[:found.start()] + apart + kept
            + "\n" * text.count("\n", found.start(), ends.end()) + text[ends.end():]
        )
        bare = F._without_literals(text)
        over = F._matching(bare, begins - 1)
        word = "|".join(map(re.escape, names))
        inside = F._map_code(text[begins: over], lambda part: re.sub(
            rf"(?<![.\w>])({word})\b|(?<=\bthis->)({word})\b",
            lambda one: f"__unbuilt_{one.group(1) or one.group(2)}", part,
        ))
        outside = lambda part: re.sub(
            rf"((?:\.|->)\s*)({word})\b(?!\s*\()", r"\1__unbuilt_\2", part
        )
        text = (
            F._map_code(text[:begins], outside) + F._map_code(inside, outside)
            + F._map_code(text[over:], outside)
        )
        at = 0


_A_NAMED_POINTER = re.compile(
    r"\btypedef\s+([\w\s*]+?)\(\s*\*\s*([A-Za-z_]\w*)\s*\)\s*\(([^(){};]*)\)\s*;"
    r"|\busing\s+([A-Za-z_]\w*)\s*=\s*([\w\s*]+?)\(\s*\*\s*\)\s*\(([^(){};]*)\)\s*;"
)
_A_POINTER_ARGUMENT = re.compile(
    r"(?<=[<,])\s*([A-Za-z_][\w\s*]*?)\(\s*\*\s*\)\s*\(([^(){};]*)\)(?=\s*[,>])"
)


#: `const char *name{"x"};`, from the end of what comes before it.
_A_POINTER_IN_BRACES = re.compile(
    r"(?:(?<=[;{}():])|(?<=\A))(\s*(?:(?:const|static|constexpr|unsigned|signed|struct)\s+)*"
    r"[A-Za-z_][\w:]*(?:\s+const)?\s*(?:\*\s*(?:const\b\s*)?)+)([A-Za-z_]\w*)\s*(\{)"
)


def _pointers_given_in_braces(text: str, frontend) -> str:
    """`int *p{&k};` as `int *p = &k;`, and `int *p{};` as a null one."""

    F = frontend
    bare = F._without_literals(text)
    for found in reversed(list(_A_POINTER_IN_BRACES.finditer(bare))):
        if re.match(r"\s*(?:return|delete|throw|case|else|goto)\b", found.group(1)):
            continue
        shut = F._matching(bare, found.start(3)) - 1
        if re.compile(r"\s*;").match(bare, shut + 1) is None:
            continue
        inside = text[found.end(): shut].strip()
        if inside.startswith("{") or len(F._split_arguments(inside or "0")) != 1:
            continue
        text = f"{text[:found.start(3)]} = {inside or '0'}{text[shut + 1:]}"
    return text


def _function_pointers_named(text: str, frontend) -> str:
    """`unique_ptr<FILE, int (*)(FILE *)>` with that type a name of its own.

    C writes a member of it around the name, which is not where a template's
    copy puts one; and a name declared after the class the copy becomes is
    no name to it. So each is declared where function types are, on top.
    """

    F = frontend
    named: "dict[tuple[str, str], str]" = {}

    def name_of(returns: str, parameters: str) -> str:
        key = (" ".join(returns.split()), " ".join(parameters.split()))
        return named.setdefault(key, f"{F._FUNCTION_TYPE}type_{len(named)}")

    bare = F._without_literals(text)
    for found in reversed(list(_A_NAMED_POINTER.finditer(bare))):
        name = found.group(2) or found.group(4)
        if F._depth_at(bare, found.start()) != 0 or not re.search(
            rf"[<,]\s*{name}\s*[,>]", bare
        ):
            continue
        spelled = name_of(
            found.group(1) or found.group(5),
            found.group(3) if found.group(2) else found.group(6),
        )
        text = (
            text[:found.start()] + "\n" * found.group().count("\n")
            + re.sub(rf"(?<![.\w>]){name}\b", spelled, text[found.end():])
        )
    text = F._map_code(text, lambda part: _A_POINTER_ARGUMENT.sub(
        lambda one: name_of(one.group(1), one.group(2)), part
    ))
    answers = {name: returns for (returns, _parameters), name in named.items()}
    # A lambda that captures nothing, given where one of those is held, is a
    # pointer to a function: so it is written as the function.
    at = 0
    while named:
        bare = F._without_literals(text)
        found = re.compile(
            rf"\b({F._FUNCTION_TYPE}type_\d+)\s*>\s*(?:[A-Za-z_]\w*\s*)?[({{]"
        ).search(bare, at)
        if found is None:
            break
        at = found.end()
        shut = (
            F._closing_paren(bare, at - 1) if bare[at - 1] == "("
            else F._matching(bare, at - 1) - 1
        )
        given = re.compile(r"[,({]\s*(\[\s*\]\s*(\())").search(bare, at - 1, max(shut, at))
        if given is None:
            continue
        ends = F._closing_paren(bare, given.start(2))
        opens = re.compile(r"\s*(?:->[^{]*)?\{").match(bare, ends + 1)
        if opens is None:
            continue
        closing = F._matching(bare, opens.end() - 1)
        outside = f"__py2bin_given_{len(answers)}_{at}"
        begins = _before_the_function(text, F, found.start())
        made = (
            f"{answers[found.group(1)]} {outside}{text[given.start(2): ends + 1]} "
            f"{text[opens.end() - 1: closing]}\n"
        )
        text = (
            text[:begins] + made + text[begins: given.start(1)]
            + f"&{outside}" + text[closing:]
        )
        at = found.start() + len(made)
    return "".join(
        f"typedef {returns} (*{name})({parameters or 'void'});\n"
        for (returns, parameters), name in named.items()
    ) + text


def _fixed_keys_as_keys(text: str, frontend) -> str:
    """`pair<const int, V>`, what a map holds, as the `pair<int, V>` it is here.

    Not `pair<const char *, V>`: that `const` is of what is pointed at.
    """

    return frontend._map_code(
        text,
        lambda part: re.sub(
            r"(?<![.\w>])(pair\s*<\s*)(?:const\s+([A-Za-z_][\w:\s]*?)|([A-Za-z_][\w:\s]*?)\s+const)(?=\s*,)",
            lambda one: one.group(1) + (one.group(2) or one.group(3)),
            part,
        ),
    )


def _aliases_of_copies_as_arguments(text: str, frontend) -> str:
    """`vector<V>` where `using V = variant<int, string>;`, spelled out.

    The copy of `vector` is made for what is written, and one made for `V`
    held a type no later pass knew the members of.
    """

    F = frontend
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _AN_ALIAS_OF_A_COPY.search(bare, at)
        if found is None:
            return text
        at = found.end()
        name = found.group(1) or found.group(4)
        spelled = " ".join((found.group(2) or found.group(3)).split())
        if re.search(r">\s*$", bare[: found.start()]) or spelled.count("<") != spelled.count(">"):
            continue  # an alias template, whose arguments are not known here
        if len(re.findall(
            rf"\b(?:using\s+{name}\s*=|(?:struct|class|typename|enum)\s+{name}\b)", bare
        )) > 1:
            continue
        # As far as the block it is declared in goes.
        ends = _where_its_block_ends(bare, found.start())
        text = text[: at] + re.sub(
            rf"(?<=[<,])(\s*(?:const\s+)?){name}(?=\s*[*&]*\s*(?:,|>))",
            lambda one: f"{one.group(1)}{spelled}",
            text[at: ends],
        ) + text[ends:]


def _where_its_block_ends(bare: str, at: int) -> int:
    depth = 0
    for index in range(at, len(bare)):
        if bare[index] == "{":
            depth += 1
        elif bare[index] == "}":
            depth -= 1
            if depth < 0:
                return index
    return len(bare)


def _before_the_function(text: str, frontend, at: int) -> int:
    """Where the outermost thing `at` stands in begins."""

    bare = frontend._without_literals(text)
    depth, since = 0, 0
    index = 0
    while index < at:
        letter = bare[index]
        if letter == "{":
            depth += 1
        elif letter == "}":
            depth -= 1
            if depth == 0:
                since = index + 1
        elif letter == ";" and depth == 0:
            since = index + 1
        elif letter == "#" and depth == 0:
            index = frontend._after_directive(bare, index)
            since = index + 1
        index += 1
    # Past a class's own `;`, and on to what is written.
    return since + len(re.match(r"[\s;]*", bare[since:]).group())


def _pack_lambdas_as_templates(text: str, frontend) -> str:
    """`auto f = [&n](auto... xs) { ... };` as the function template it is.

    Where it is only called. What it captures is handed to it at each call:
    the thing itself where it is held by reference, and a copy made where
    the lambda stood where it is held by value.
    """

    F = frontend
    text = _packs_applied(text, F)
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_PACK_LAMBDA.search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_paren(bare, found.end() - 1)
        parameters = text[found.end(): shut]
        opens = re.compile(
            r"\s*(?:mutable\s*)?(?:->\s*([A-Za-z_][\w:<>,\s*&]*?)\s*)?\{"
        ).match(bare, shut + 1)
        if shut < 0 or opens is None or "..." not in parameters:
            continue
        closing = F._matching(bare, opens.end() - 1)
        ends = re.compile(r"\s*;").match(bare, closing)
        if ends is None:
            continue
        name = found.group(1)
        body = bare[opens.end() - 1: closing]
        begins = _before_the_function(text, F, found.start())
        declared = r"[\w>*&]\s*[\s*&]([A-Za-z_]\w*)\s*(?=[;=,(){\[:])"
        locals_seen = {
            one.group(1) for one in re.finditer(declared, bare[begins: found.start()])
        }
        own = set(_A_WORD.findall(parameters))
        for one in re.finditer(declared, body):
            first = re.search(rf"(?<![\w.>]){one.group(1)}\b", body)
            if first is not None and first.start() == one.start(1):
                own.add(one.group(1))  # declared in it before it is used
        captured = _what_is_captured(
            text[found.start(2): found.end(2)], (locals_seen - own) & set(_A_WORD.findall(body)), F
        )
        if captured is None:
            continue
        after = bare[ends.end(): _where_its_block_ends(bare, ends.end())]
        used = [one for one in re.finditer(rf"(?<![.\w>]){re.escape(name)}\b", after)]
        if any(re.match(r"\s*\(", after[one.end():]) is None for one in used):
            continue  # handed on, and not only called
        kinds, written, kept, given = [], [], "", []
        for held, value in captured:
            kind = f"__Held{len(given)}"
            kinds.append(f"typename {kind}")
            written.append(f"{kind} &{held}")
            if value is None and re.search(
                rf"[\w>*&]\s*[\s*&]{re.escape(held)}\s*(?==(?!=)|[;,(){{\[:])", _no_statements(after)
            ):
                # Another of that name is where it is called.
                copy = f"__py2bin_held_{held}_{at}"
                kept += f"auto &{copy} = {held}; "
                given.append(copy)
            elif value is None:
                given.append(held)
            else:
                copy = f"__py2bin_kept_{held}_{at}"
                kept += f"auto {copy} = {value}; "
                given.append(copy)
        for one in F._split_arguments(parameters):
            one = one.strip()
            if re.search(r"\bauto\b", one):
                kind = f"__Kind{len(kinds)}"
                pack = "..." in one
                kinds.append(f"typename{'...' if pack else ''} {kind}")
                one = re.sub(r"\bauto\b", kind, one)
            written.append(one)
        outside = f"__py2bin_of_any_{name}_{at}"
        made = (
            f"template<{', '.join(kinds)}> {opens.group(1) or 'auto'} {outside}({', '.join(written)}) "
            f"{text[opens.end() - 1: closing]}\n"
        )
        rest = text[ends.end():]
        for one in reversed(used):
            tail = rest[one.end():]
            if given:
                paren = tail.index("(") + 1
                more = "" if tail[paren:].lstrip().startswith(")") else ", "
                tail = f"({', '.join(given)}{more}{tail[paren:]}"
            rest = rest[: one.start()] + outside + tail
        text = (
            text[:begins] + made + text[begins: found.start()] + kept
            + "\n" * text.count("\n", found.start(), ends.end()) + rest
        )
        at = 0


def _what_is_captured(
    listed: str, used: "set[str]", F
) -> "list[tuple[str, str | None]] | None":
    """Each name a lambda holds and what it is a copy of, None for what it
    refers to; None altogether where that cannot be said."""

    every, held = "", {}
    for one in F._split_arguments(listed):
        one = one.strip()
        if one in ("&", "="):
            every = one
        elif re.fullmatch(r"&\s*[A-Za-z_]\w*", one):
            held[one[1:].strip()] = None
        elif re.fullmatch(r"[A-Za-z_]\w*", one) and one != "this":
            held[one] = one
        elif re.fullmatch(r"[A-Za-z_]\w*\s*=[^=].*", one, re.S):
            name, _, value = one.partition("=")
            held[name.strip()] = value.strip()
        elif one:
            return None
    for name in sorted(used - set(held)):
        if not every:
            return None
        held[name] = None if every == "&" else name
    return list(held.items())


def _packs_applied(text: str, F) -> str:
    """`apply([](auto... x) { ... }, t)` as the call with each of `t`."""

    from .cpp_variants import _Kinds

    at = len(text) + 1
    counter = 0
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.finditer(r"(?<![.\w>])apply\s*\(\s*(?=\[)", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        opened = bare.index("(", found.start())
        shut = F._closing_paren(bare, opened)
        given = [one.strip() for one in F._split_arguments(text[opened + 1: shut])]
        if shut < 0 or len(given) != 2 or not re.match(r"\[[^\]]*\]\s*\([^)]*\bauto\b[^)]*\.\.\.", given[0]):
            continue
        made = re.match(r"make_tuple\s*\(", given[1])
        if made is not None:
            many = len(F._split_arguments(given[1][made.end(): -1])) if given[1][made.end(): -1].strip() else 0
        else:
            held = _Kinds(text, F).of(given[1], found.start())
            if held is None or held[0] != "tuple":
                continue
            many = len(held[1])
        begins = F._statement_holding(bare, found.start())
        if begins is None:
            continue
        counter += 1
        whole = f"__py2bin_applied_{counter}"
        each = ", ".join(f"get<{one}>({whole})" for one in range(many))
        # What has a name is what is applied to, and not a copy of it.
        named = re.fullmatch(r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*", given[1])
        text = (
            f"{text[:begins]} auto {'&' if named else ''}{whole} = {given[1]}; auto {whole}_by = {given[0]}; "
            f"{text[begins: found.start()]}{whole}_by({each}){text[shut + 1:]}"
        )


def _static_templates_outside(text: str, frontend) -> str:
    """A static member template as a function template, called by its class.

    Only one that names nothing else of its class: inside it, such a name
    would mean another. Of a class template it takes the class's parameters
    in front of its own, `Q<int>::make<long>` being both of them.
    """

    F = frontend
    at = 0
    while True:
        bare = F._without_literals(text)
        found = _A_STATIC_TEMPLATE.search(bare, at)
        if found is None:
            return text
        at = found.end()
        owner = F._enclosing_class(text, found.start())
        head = next(F._heads_of(text, owner), None) if owner else None
        if head is None:
            continue
        pattern = re.search(
            r"\btemplate\s*<([^;{}]*)>\s*$", bare[max(0, head.start() - 200): head.start()]
        )
        if pattern is not None and re.search(r"[<=]|\.\.\.", pattern.group(1)):
            continue
        shut = F._closing_paren(bare, found.end() - 1)
        opens = re.compile(r"\s*(?:noexcept\s*)?\{").match(bare, shut + 1)
        if shut < 0 or opens is None:
            continue
        closing = F._matching(bare, opens.end() - 1)
        ends = F._matching(bare, head.end() - 1)
        others = bare[head.end(): found.start()] + bare[closing: ends - 1]
        declared = {
            one.group(1)
            for one in re.finditer(
                r"([A-Za-z_]\w*)\s*(?=[;=,(\[{])", F._at_its_own_level(others)
            )
        }
        name = found.group(3)
        if re.search(
            rf"(?<![\w.:>]){re.escape(name)}\s*[(<]", others + bare[shut: closing]
        ):
            continue  # its class calls it by its name alone, so it stays there
        own = set(_A_WORD.findall(bare[found.start(): shut]))
        used = (declared | {"this"}) & (set(_A_WORD.findall(bare[shut: closing])) - own)
        # What is static too is `S::base` from outside; of a class template,
        # it would need the class's own arguments.
        level = F._at_its_own_level(others)
        if used and (pattern is not None or not all(
            re.search(rf"\bstatic\b[^;{{}}()]*(?<![\w.]){re.escape(one)}\s*[;=,(\[{{]", level)
            and re.search(rf"[\w>*&]\s+[*&]?{re.escape(one)}\s*[;=,]", bare[shut: closing]) is None
            for one in used
        )):
            continue
        outside = f"{owner}__of_any_{name}"
        made = (
            f"template<{pattern.group(1) + ', ' if pattern else ''}{found.group(1)}> "
            f"{found.group(2).strip()} {outside}"
            f"{text[found.end() - 1: shut + 1]}"
            + (
                F._map_code(text[shut + 1: closing], lambda part: re.sub(
                    rf"(?<![\w.:>])({'|'.join(map(re.escape, sorted(used)))})\b",
                    rf"{owner}::\1", part,
                ))
                if used else text[shut + 1: closing]
            )
            + "\n"
        )
        begins = _before_the_function(text, F, head.start())
        without = (
            text[:begins] + made + text[begins: found.start()]
            + "\n" * text.count("\n", found.start(), closing) + text[closing:]
        )
        if pattern is None:
            text = re.sub(
                rf"(?<![.\w>]){re.escape(owner)}\s*::\s*(?:template\s+)?{re.escape(name)}\b",
                outside, without,
            )
        else:
            text = re.sub(
                rf"(?<![.\w>]){re.escape(owner)}\s*<((?:[^<>;{{}}]|<[^<>;{{}}]*>)*)>\s*::\s*"
                rf"(?:template\s+)?{re.escape(name)}\b\s*(<?)",
                lambda one: f"{outside}<{one.group(1)}{', ' if one.group(2) else '>'}",
                without,
            )
        at = 0
