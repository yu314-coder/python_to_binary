"""`pair<int &, string>` and `tuple<T &, ...>`, as a class with those members.

The templates keep a member as a value, and a reference kept as one is a
pointer that an assignment moves. Written out as a class of its own,

    struct __py2bin_refs_1 { int &first; string second; ... };

a copy names what the first one names and an assignment writes through it, which
is what C++ does with either.
"""

from . import patterns as re

PREFIX = "__py2bin_refs_"


def _item_start(bare: str, at: int) -> int:
    """Where what stands at file scope around `at` begins."""

    depth, begin = 0, 0
    for one in re.finditer(r"[{}();]|^[ \t]*#(?:[^\n\\]|\\\n|\\.)*", bare[:at], re.M):
        letter = one.group()[0]
        if one.group().lstrip().startswith("#"):
            if depth == 0:
                begin = one.end()
        elif letter in "{(":
            depth += 1
        elif letter in "})":
            depth -= 1
        if depth == 0 and letter in "};":
            begin = one.end()
    return begin


def _written(name: str, kind: str, held: "list[str]") -> str:
    names = ["first", "second"] if kind == "pair" else [f"__e{one}" for one in range(len(held))]
    each = list(zip(held, names))
    taken = [
        one if one.endswith("&") else f"const {one} &" if "*" not in one else f"{one} "
        for one in held
    ]
    plain = [re.sub(r"\bconst\b|&", " ", one).strip() if one.endswith("&") else one for one in held]
    made = (
        f"struct {name} {{ {' '.join(f'{one} {called};' for one, called in each)} "
        f"{name}({', '.join(f'{one} __a{index}' for index, one in enumerate(taken))}) : "
        f"{', '.join(f'{called}(__a{index})' for index, called in enumerate(names))} {{}} "
        f"{name}(const {name} &__o) : {', '.join(f'{called}(__o.{called})' for called in names)} {{}} "
    )
    if not any(re.match(r"const\b.*&$", one) for one in held):
        made += (
            f"{name} &operator=(const {name} &__o) "
            f"{{ {' '.join(f'{called} = __o.{called};' for called in names)} return *this; }} "
        )
        if kind == "pair":
            made += (
                f"{name} &operator=(const pair<{', '.join(plain)}> &__o) "
                f"{{ {' '.join(f'{called} = __o.{called};' for called in names)} return *this; }} "
            )
    return made + "};\n"


_A_TIE_KEPT = re.compile(r"(?<![\w.>])auto\s+([A-Za-z_]\w*)\s*=\s*(?:std\s*::\s*)?tie\s*(\()")


def _ties_kept(text: str, F) -> str:
    """`auto both = std::tie(n, s);` with its type written out."""

    bare = F._without_literals(text)
    if any(
        F._depth_at(bare, one.start()) == 0
        for one in re.finditer(r"[\w>&*]\s+[&*]*tie\s*\([^()]*\)\s*\{", bare)
    ):
        return text  # the program's own
    for one in reversed(list(_A_TIE_KEPT.finditer(bare))):
        shut = F._closing_paren(bare, one.start(2))
        if re.compile(r"\s*;").match(bare, shut + 1) is None or F._inside_a_template_pattern(text, one.start()):
            continue
        given = [each.strip() for each in F._split_arguments(text[one.end(): shut])]
        kinds = [(F._deduced_type(each, text, one.start()) or "").strip().rstrip("&").strip() for each in given]
        if not kinds or not all(kinds) or any("auto" in kind for kind in kinds):
            continue
        fixed = [F._how_it_is_held(each, bare, one.start())[0] for each in given]
        if None in fixed:
            continue
        held = ", ".join(
            f"const {kind} &" if const and not re.match(r"const\b", kind) else f"{kind} &"
            for kind, const in zip(kinds, fixed)
        )
        text = f"{text[:one.start()]}tuple<{held}> {one.group(1)}({', '.join(given)}){text[shut + 1:]}"
        bare = F._without_literals(text)
    return text


def held_as_members(text: str, F) -> str:
    """Every such type the program writes, with a class in its place."""

    made: "dict[tuple, str]" = {}
    if "tie" in text:
        text = _ties_kept(text, F)
    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"(?<![\w.])(?:std\s*::\s*)?\b(pair|tuple)\s*(<)").search(bare, at)
        if found is None:
            break
        at = found.end()
        shut = F._closing_angle(bare, found.start(2))
        if shut < 0:
            continue
        held = [
            re.sub(r"\s*&$", " &", re.sub(r"\s+", " ", one.strip()))
            for one in F._split_template_arguments(bare[found.end(): shut])
        ]
        if not any(one.endswith("&") for one in held) or (
            F._inside_a_template_pattern(text, found.start())
        ) or re.search(r"\btemplate\s*<[^<>]*>[^;{}]*$", bare[max(0, found.start() - 400): found.start()]):
            continue
        if any(one.endswith("&&") or "auto" in one or "..." in one for one in held):
            raise F.CppTranslationError(
                "<c++>", F._line_of(text, found.start()),
                f"a {found.group(1)} holding `{', '.join(held)}`; name what it holds one at a time",
            )
        key = (found.group(1), *held)
        name = made.get(key)
        ahead = ""
        if name is None:
            name = made[key] = f"{PREFIX}{len(made) + 1}"
            ahead = _written(name, found.group(1), held)
        begin = _item_start(bare, found.start())
        text = (
            f"{text[:begin]}{ahead}{text[begin: found.start()]}{name}{text[shut + 1:]}"
        )
        at = found.start() + len(ahead) + len(name)
    if not made:
        return text
    # `apply(f, v)`: f called with what v holds.
    at = 0
    counted = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"(?<![\w.>])(?:std\s*::\s*)?\bapply\s*(\()").search(bare, at)
        if found is None:
            break
        at = found.end()
        shut = F._closing_paren(bare, found.start(1))
        given = F._split_arguments(text[found.end(): shut]) if shut > 0 else []
        if len(given) != 2:
            continue
        value = given[1].strip()
        kind = re.sub(r"\b(?:const|struct)\b|[&\s]", "", F._deduced_type(value, text, found.start()) or "")
        if not kind.startswith(PREFIX) or not value.isidentifier():
            continue
        holds = next(key for key, name in made.items() if name == kind)
        names = ["first", "second"] if holds[0] == "pair" else [f"__e{one}" for one in range(len(holds) - 1)]
        called, ahead = given[0].strip(), ""
        if called.startswith("["):
            counted += 1
            ahead = f"auto __py2bin_applied_{counted} = {called}; "
            called = f"__py2bin_applied_{counted}"
        begin = F._statement_start(text, found.start())
        if ahead:
            # Made ahead of the statement: what it copies has to be what it
            # would have been, which nothing before it there may change.
            kept = F._split_arguments(given[0].strip()[1:].partition("]")[0])
            if not all(one.strip().startswith("&") or one.strip() in ("", "this") for one in kept) and (
                re.fullmatch(r"\s*(?:return|(?:[\w:<>&*\s]+\s)?\w+\s*=)?\s*", text[begin: found.start()]) is None
            ) and re.search(r"[({]|\+\+|--|(?<![=!<>])=(?!=)|>>", bare[begin: found.start()]):
                continue
        text = (
            f"{text[:begin]}{ahead}{text[begin: found.start()]}"
            f"{called}({', '.join(f'{value}.{one}' for one in names)}){text[shut + 1:]}"
        )
        at = begin + len(ahead)
    # `get<0>(v)`, whose `v` is one of these.
    at = 0
    while True:
        bare = F._without_literals(text)
        found = re.compile(r"(?<![\w.>])(?:std\s*::\s*)?\bget\s*<\s*(\d+)\s*>\s*(\()").search(bare, at)
        if found is None:
            return text
        at = found.end()
        shut = F._closing_paren(bare, found.start(2))
        value = text[found.end(): shut].strip()
        kind = re.sub(r"\b(?:const|struct)\b|[&\s]", "", F._deduced_type(value, text, found.start()) or "")
        if not kind.startswith(PREFIX):
            continue
        paired = next(key[0] for key, name in made.items() if name == kind) == "pair"
        which = int(found.group(1))
        called = ("first", "second")[which] if paired and which < 2 else f"__e{which}"
        text = f"{text[:found.start()]}{value}.{called}{text[shut + 1:]}"
        at = found.start()

