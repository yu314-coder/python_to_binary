"""<any>: one value of whatever type it was last given.

What an `any` may hold is not said where it is declared, but a program can
only use what it asks for by name: `any_cast<T>(a)`. So the class is written
for one program at a time, with a constructor and an assignment for each type
named that way and for every number, and a tag saying which is held:

    any a = 5;                  a.__kind is int's, a.__held an int of its own
    any_cast<int>(a)            __any_value<int>(a), which throws if it is not
    any_cast<int>(&a)           __any_if<int>(&a), which answers null
    any_cast<int &>(a)          __any_ref<int>(a)
    a.type() == typeid(int)     (a.__kind == ...)

What it holds is somewhere else and reached by address, since a class with an
`any` in it can be held in one.

C++ keeps the type exactly as it was given: a `float` put in is not there for
one who asks for a `double`. So none of these constructors may be reached by a
conversion. Each parameter is named `__args_any`, and `held_exactly` refuses a
call of one with anything but the type it is written for.
"""

from __future__ import annotations

import re

_PLACE = "/*ANYTHING*/"

#: Every number and what a string literal is, which are named by no cast where
#: a program only asks whether there is a value at all.
_ALWAYS = (
    "bool", "char", "signed char", "unsigned char", "short", "unsigned short",
    "int", "unsigned int", "long", "unsigned long", "long long",
    "unsigned long long", "float", "double", "const char *",
)

HEADER = (
    "\n#include <utility>\n#include <exception>\n#include <typeinfo>\n#include <cstdlib>\n"
    "namespace std {\n"
    "class bad_any_cast : public bad_cast {\npublic:\n"
    "    const char *what() const { return \"bad any cast\"; }\n};\n"
    "}\n"
    "void __py2bin_throw_bad_any_cast(void) { throw std::bad_any_cast(); }\n"
    f"{_PLACE}\n"
)

_ASKED = re.compile(
    r"(?<![\w>])(?:std\s*::\s*)?(any_cast|make_any|typeid)\s*(?=[<(])|(?:\.|->)\s*(?:template\s+)?(emplace)\s*(?=<)"
)
_KIND = "__py2bin_any_kind"
_KIND_ASKED = re.compile(rf"\b{_KIND}\s*\(")

#: What each type a program's `any` holds is numbered, by its one spelling.
_NUMBERED: "dict[str, int]" = {}


def _bare(spelled: str) -> str:
    """The type without what a cast may add: `const T &` asks for a `T`."""

    spelled = re.sub(r"\bstd\s*::\s*", "", spelled).strip()
    spelled = re.sub(r"&+\s*$", "", spelled).strip()
    if "*" not in spelled:
        spelled = re.sub(r"\b(?:const|volatile)\b", " ", spelled)
    elif spelled.endswith("const"):
        spelled = spelled[: -len("const")]
    return " ".join(re.sub(r"\b(?:struct|class|typename)\b", " ", spelled).split())


def _spelled_out(kind: str, aliases: "dict[str, str]") -> str:
    for _round in range(8):
        read = re.sub(
            r"(?<![\w:])[A-Za-z_]\w*", lambda m: aliases.get(m.group(), m.group()), kind
        )
        if read == kind:
            break
        kind = read
    return _bare(kind)


def _key(kind: str, F) -> str:
    return F._instantiated_name("held", [re.sub(r"\b_Bool\b", "bool", _bare(kind))])


def _is_a_number(kind: str) -> bool:
    return kind in _ALWAYS or "*" in kind


def _written(kinds: "list[str]") -> str:
    """The class, for these types."""

    every = list(enumerate(kinds, 1))
    objects = [(at, kind) for at, kind in every if not _is_a_number(kind)]

    def each(said: str, of=every) -> str:
        return " ".join(
            f"if (__was == {at}) {{ {said.replace('@', str(at)).replace('$', kind)} return; }}"
            for at, kind in of
        )

    lines = [
        "namespace std {",
        "class any {",
        "public:",
        "    int __kind;",
        "    void *__held;",
        "    any() { __kind = 0; __held = (void *)0; }",
        "    any(const any &__o_other) { __kind = 0; __held = (void *)0; __copies(__o_other); }",
        "    void __py2bin_move_from(any &__o_other) {",
        "        __kind = __o_other.__kind; __held = __o_other.__held;",
        "        __o_other.__kind = 0; __o_other.__held = (void *)0;",
        "    }",
        "    any &__py2bin_move_over(any &__o_other) {",
        "        if (this != &__o_other) { any __o_made; __o_made.__py2bin_move_from(__o_other); swap(__o_made); }",
        "        return *this;",
        "    }",
        "    ~any() { reset(); }",
        "    any &operator=(const any &__o_other) {",
        "        if (this != &__o_other) { any __o_made(__o_other); swap(__o_made); }",
        "        return *this;",
        "    }",
        "    bool has_value() const { return __kind != 0; }",
        "    void swap(any &__o_other) {",
        "        int __k = __kind; void *__h = __held;",
        "        __kind = __o_other.__kind; __held = __o_other.__held;",
        "        __o_other.__kind = __k; __o_other.__held = __h;",
        "    }",
        "    void reset() {",
        "        int __was = __kind; void *__h = __held;",
        "        __kind = 0; __held = (void *)0;",
        "        if (__was == 0) { return; }",
        "        " + " ".join(
            f"if (__was == {at}) {{ {kind} *__p = ({kind} *)__h; __p->~{kind}(); }}"
            for at, kind in objects
        ),
        "        free(__h);",
        "    }",
        "    void __copies(const any &__o_other) {",
        "        int __was = __o_other.__kind;",
        "        if (__was == 0) { return; }",
        "        " + each(
            "$ *__from = ($ *)__o_other.__held; $ *__p = ($ *)malloc(sizeof($)); "
            "__py2bin_copy_into(__p, __from); __held = (void *)__p; __kind = @;"
        ),
        "    }",
        "    any &__takes(int __k, void *__h) { __kind = __k; __held = __h; return *this; }",
        *(
            f"    any({kind} __args_any) {{ __kind = 0; __held = (void *)0; "
            f"{kind} *__p = ({kind} *)malloc(sizeof({kind})); "
            f"__py2bin_copy_into(__p, &__args_any); __held = (void *)__p; __kind = {at}; }}"
            for at, kind in every
        ),
        # Made first, so what is given may be read out of what is held.
        *(
            f"    any &operator=({kind} __args_any) {{ "
            f"{kind} *__p = ({kind} *)malloc(sizeof({kind})); "
            f"__py2bin_copy_into(__p, &__args_any); reset(); "
            f"__held = (void *)__p; __kind = {at}; return *this; }}"
            for at, kind in every
        ),
        "};",
        "any __any_holding(int __k, void *__h) { any __o_made; __o_made.__takes(__k, __h); return __o_made; }",
        "void swap(any &__o_one, any &__o_two) { __o_one.swap(__o_two); }",
        "template<typename T> T *__any_if(const any *__o_a) {",
        f"    if (__o_a != 0 && __o_a->__kind == {_KIND}(T)) {{ return (T *)__o_a->__held; }}",
        "    return (T *)0;",
        "}",
        "template<typename T> T &__any_ref(const any &__o_a) {",
        f"    if (__o_a.__kind != {_KIND}(T)) {{ __py2bin_throw_bad_any_cast(); }}",
        "    return *(T *)__o_a.__held;",
        "}",
        "template<typename T> T __any_value(const any &__o_a) {",
        f"    if (__o_a.__kind != {_KIND}(T)) {{ __py2bin_throw_bad_any_cast(); }}",
        "    return *(T *)__o_a.__held;",
        "}",
        "}",
    ]
    return " ".join(" ".join(lines).split("\n"))


def written(pasted: str, F) -> str:
    """The unit with the class, and each use of it said as what it calls."""

    _NUMBERED.clear()
    if _PLACE not in pasted:
        return pasted
    bare = F._without_literals(pasted)
    start = bare.find("__py2bin_throw_bad_any_cast(void)")
    aliases = {
        one.group(1): one.group(2)
        for one in re.finditer(r"\busing\s+([A-Za-z_]\w*)\s*=\s*([^;{}()=]+);", bare[start:])
        if not re.search(r"\btemplate\s*<[^;{}]*>\s*$", bare[start: start + one.start()])
    }
    for one in re.finditer(r"\btypedef\s+([^;{}()]+?[\s*&>])([A-Za-z_]\w*)\s*;", bare[start:]):
        aliases[one.group(2)] = one.group(1).strip()
    unsettled = {
        name
        for head in re.finditer(r"\btemplate\s*<([^;{}()]*?)>\s*(?=[A-Za-z_\[])", bare)
        for name in re.findall(r"(?:typename|class)\s*(?:\.\.\.\s*)?([A-Za-z_]\w*)", head.group(1))
    }
    asked = list(_ALWAYS)
    asked += [one for one in _named_as_arguments(bare, start, F)]
    kinds: "list[str]" = []
    keys: "set[str]" = set()
    for one in asked:
        kind = _spelled_out(one, aliases)
        if not kind or kind in ("any", "void", "auto") or set(re.findall(r"[A-Za-z_]\w*", kind)) & unsettled:
            continue
        key = _key(kind, F)
        if key not in keys:
            keys.add(key)
            kinds.append(kind)
            _NUMBERED[key] = len(kinds)
    pasted = _uses(pasted, F, aliases)
    return pasted.replace(_PLACE, _written(kinds), 1)


def _named_as_arguments(bare: str, start: int, F):
    """Every type the program names to a cast or to a template of its own.

    `p.as<Point>()` is where a `Point` is asked for when what `as` holds is
    `any_cast<T>(value)`. Only a type this program or the library declares.
    """

    classes = {one.group(2) for one in F._CLASS_HEAD.finditer(bare)}
    enums = set(re.findall(r"\benum\s+(?:class\s+|struct\s+)?([A-Za-z_]\w*)", bare[start:]))
    for found in _ASKED.finditer(bare, start):
        at = found.end()
        if bare[at] == "(":
            if found.group(1) == "typeid":
                shut = F._closing_paren(bare, at)
                said = bare[at + 1: shut].strip() if shut > 0 else ""
                head = re.match(r"(?:std\s*::\s*)?(?:const\s+)?([A-Za-z_]\w*)", said)
                if head and (
                    head.group(1) in classes | enums
                    or re.fullmatch(r"[\w\s:<>,*]+", said) and ("<" in said or said.endswith("*"))
                ):
                    yield said
            continue
        shut = F._closing_angle(bare, at)
        if shut > 0:
            yield F._split_template_arguments(bare[at + 1: shut])[0].strip()
    for found in re.finditer(r"(?<![\w])[a-z_A-Z]\w*\s*<\s*(?:std\s*::\s*)?([A-Za-z_]\w*)\s*>\s*\(", bare[start:]):
        if found.group(1) in enums or found.group(1) == "string" or (
            found.group(1) in classes and re.search(
                rf"\b(?:struct|class)\s+{found.group(1)}\b", bare[start:]
            )
        ):
            yield found.group(1)


def _uses(text: str, F, aliases: "dict[str, str]") -> str:
    """Each cast, and each question of a type, as the function it means."""

    # The last first, so an inner one is said before what holds it is read.
    at = len(text) + 1
    while True:
        bare = F._without_literals(text)
        found = None
        for one in _ASKED.finditer(bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            break
        at = found.start()
        what = found.group(1) or found.group(2)
        if what == "typeid":
            continue
        shut = F._closing_angle(bare, found.end())
        if shut < 0:
            continue
        opening = re.compile(r"\s*\(").match(bare, shut + 1)
        closing = F._closing_paren(bare, opening.end() - 1) if opening else -1
        if closing < 0:
            continue
        spelled = text[found.end() + 1: shut].strip()
        kind = _spelled_out(spelled, aliases)
        inside = text[opening.end(): closing].strip()
        if what == "any_cast":
            moved = re.fullmatch(r"(?:std\s*::\s*)?move\s*\((.*)\)", inside, re.S)
            read = str(F._deduced_type(inside, text, at) or "")
            if inside.startswith("&") or read.rstrip().endswith("*") or inside in ("nullptr", "this"):
                said = f"std::__any_if<{kind}>({inside})"
            elif spelled.rstrip().endswith("&"):
                said = f"std::__any_ref<{kind}>({inside})"
            elif moved is not None:
                said = f"{kind}(std::move(std::__any_ref<{kind}>({moved.group(1)})))"
            else:
                said = f"std::__any_value<{kind}>({inside})"
        elif what == "make_any":
            said = f"std::__any_holding({_KIND}({kind}), (void *)new {kind}({inside}))"
        else:
            receiver = F._receiver_before(bare, at)
            held = _bare(str(F._deduced_type(receiver, text, at) or "")).rstrip("*").strip()
            if held != "any":
                continue
            begins = bare.rfind(receiver, 0, at)
            if (
                re.search(r"[;{}]\s*$", bare[:begins]) is None
                or re.match(r"\s*;", bare[closing + 1:]) is None
            ):
                raise F.CppTranslationError(
                    "<c++>", F._line_of(text, at),
                    "what `emplace` on a std::any answers is not read here: "
                    "make it a statement of its own, and ask `any_cast` for "
                    "the value after it",
                )
            # Emptied before the new one is built, as C++ does it.
            reached = text[at: at + 2] if text.startswith("->", at) else "."
            whole = text[begins: at].rstrip()
            said = (
                f"{reached}reset(); {whole}{reached}__takes({_KIND}({kind}), "
                f"(void *)new {kind}({inside}))"
            )
        text = text[:at] + said + text[closing + 1:]
    return _types_compared(text, F, aliases)


_TYPE_ASKED = r"(?:\.|->)\s*type\s*\(\s*\)"


def _types_compared(text: str, F, aliases: "dict[str, str]") -> str:
    """`a.type() == typeid(T)` as the tags it compares."""

    at = 0
    asked = re.compile(_TYPE_ASKED)
    while True:
        bare = F._without_literals(text)
        found = asked.search(bare, at)
        if found is None:
            return text
        at = found.end()
        receiver = F._receiver_before(bare, found.start())
        held = _bare(str(F._deduced_type(receiver, text, found.start()) or "")).rstrip("*").strip()
        if held and held != "any":
            continue
        begins = bare.rfind(receiver, 0, found.start()) if receiver else -1
        if begins < 0:
            continue
        mine = f"{text[begins: found.start()]}{text[found.start(): found.end()].split('type')[0]}__kind"
        after = re.compile(r"\s*(==|!=)\s*(?:typeid\s*(\()|)").match(bare, found.end())
        before = re.compile(r"typeid\s*\(([^()]*)\)\s*(==|!=)\s*$").search(bare[:begins])
        if after is not None and after.group(2):
            shut = F._closing_paren(bare, after.end() - 1)
            said = (
                f"({mine} {after.group(1)} "
                f"{_tag(text[after.end(): shut], aliases)})"
            )
            text = text[:begins] + said + text[shut + 1:]
            at = begins + len(said)
        elif after is not None:
            other = re.compile(rf"([\w.\[\]>-]+?)({_TYPE_ASKED})").match(bare, after.end())
            if other is None:
                _refuse_a_type(text, found.start(), F)
            reached = text[other.start(2): other.end(2)].split("type")[0]
            said = f"({mine} {after.group(1)} {other.group(1)}{reached}__kind)"
            text = text[:begins] + said + text[other.end():]
            at = begins + len(said)
        elif before is not None:
            said = f"({mine} {before.group(2)} {_tag(before.group(1), aliases)})"
            text = text[: before.start()] + said + text[found.end():]
            at = before.start() + len(said)
        elif held == "any":
            _refuse_a_type(text, found.start(), F)


def _tag(spelled: str, aliases: "dict[str, str]") -> str:
    kind = _spelled_out(spelled, aliases)
    return "0" if kind == "void" else f"{_KIND}({kind})"


def _refuse_a_type(text: str, at: int, F) -> None:
    raise F.CppTranslationError(
        "<c++>", F._line_of(text, at),
        "what `type()` of a std::any answers is only compared here: write "
        "`a.type() == typeid(T)`, or ask `any_cast<T>(&a)`",
    )


def numbered(text: str, F) -> str:
    """The tag of each type, once every template has been written out."""

    if _KIND not in text:
        return text
    while (found := _KIND_ASKED.search(text)) is not None:
        shut = F._closing_paren(text, found.end() - 1)
        kind = text[found.end(): shut]
        # One nothing is ever stored as is asked for by a tag no any has.
        tag = _NUMBERED.get(_key(kind, F), -1)
        text = text[: found.start()] + str(tag) + text[shut + 1:]
    return text


def held_exactly(parameters: str, wanted: "list[str | None]", types, given, F):
    """Refuse a value an `any` would hold as another type than its own."""

    if "__args_any" not in parameters:
        return
    held = wanted[0] if wanted else None
    if held is not None:
        code = F._type_code(held)
        taken = types[0]
        if taken in (code, F._without_a_class_star(code)) or {taken, code} == {"bool", "_Bool"}:
            return
    said = " ".join(str(given[0]).split())[:80] if given else ""
    what = f"a {held}" if held else "of a type py2bin cannot read here"
    raise F.CppTranslationError(
        "<c++>", 0,
        f"a std::any is given `{said}`, which is {what}, and no `any_cast` in "
        f"this program asks for that type. py2bin writes room for the types a "
        f"program asks for; give it one of those",
    )
