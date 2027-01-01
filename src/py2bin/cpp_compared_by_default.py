"""`bool operator==(const P &) const = default;` and `operator<=>` the same way.

C++ writes the body: each base and each member in the order they are declared,
the first that differs deciding. So does this, as the program could have:

    bool operator==(const P &__o) const {
        if (!(this->x == __o.x)) return false; ...
        return true;
    }

and `!=`, which C++ reads through `==`, beside it. A defaulted `<=>` is all
six of them.
"""

from . import patterns as re

_DEFAULTED = re.compile(
    r"(?:\[\[[^\]]*\]\]\s*)?(?:\b(?:constexpr|inline|friend)\s+)*"
    r"\b(?:bool|_Bool|auto|(?:std\s*::\s*)?(?:strong|weak|partial)_ordering)\s+"
    r"operator\s*(==|<=>)\s*\(([^(){};]*)\)\s*(?:const\b\s*)?(?:noexcept\b\s*)?=\s*default\s*;"
)
_STATIC = re.compile(r"(?<![\w])static\b[^;{}()]*;")


def _steps(names, bases, differs) -> str:
    said = []
    for base in bases:
        said.append(differs(f"(*(const {base} *)this)", f"(*(const {base} *)&__o)"))
    for name, kind in names:
        deep = getattr(kind, "array", 0)
        mine, theirs = f"this->{name}", f"__o.{name}"
        ahead = ""
        for level in range(deep):
            at = f"__at{level}"
            ahead += f"for (unsigned long {at} = 0; {at} < sizeof({mine}) / sizeof({mine}[0]); ++{at}) "
            mine, theirs = f"{mine}[{at}]", f"{theirs}[{at}]"
        step = differs(mine, theirs)
        said.append(f"{ahead}{{ {step}}} " if ahead else step)
    return "".join(said)


_EQUAL = re.compile(
    r"(?<![\w])(?:bool|_Bool)\s+operator\s*==\s*\(\s*(?:const\s+([A-Za-z_]\w*)|([A-Za-z_]\w*)\s+const|([A-Za-z_]\w*))"
    r"\s*&?\s*(?:[A-Za-z_]\w*)?\s*(,[^(){};]*)?\)\s*(?:const\b\s*)?(?:noexcept\b\s*)?(?=\{)"
)


def _not_equal_beside(text: str, F) -> str:
    """`a != b` where only `==` is written, which C++ reads as `!(a == b)`."""

    bare = F._without_literals(text)
    if "!=" not in bare:
        return text
    for found in reversed(list(_EQUAL.finditer(bare))):
        held = found.group(1) or found.group(2) or found.group(3)
        if re.search(rf"\boperator\s*!=\s*\([^()]*\b{re.escape(held)}\b", bare):
            continue
        ends = F._matching(bare, found.end())
        at = F._depth_at(bare, found.start())
        if found.group(4) is not None:
            other = re.fullmatch(
                rf",\s*(?:const\s+)?{re.escape(held)}\b(?:\s+const)?\s*&?\s*(?:[A-Za-z_]\w*)?\s*", found.group(4)
            )
            if other is None or at != 0 or re.search(
                r"(?:\btemplate\s*<[^;{}]*>|\bfriend)\s*(?:\w+\s+)*$", bare[: found.start()]
            ):
                continue
            made = f" bool operator!=(const {held} &__a, const {held} &__b) {{ return !(__a == __b); }}"
        else:
            owner = next((
                head for head in F._CLASS_HEAD.finditer(bare)
                if head.group(2) == held and head.end() <= found.start() < F._matching(bare, head.end() - 1)
            ), None)
            if owner is None:
                continue
            # A free one is written inside the class by now, and says no `const`.
            kept = " const" if re.search(r"\)\s*const\b[\s\w]*$", bare[found.start(): found.end()]) else ""
            made = f" bool operator!=(const {held} &__o){kept} {{ return !(*this == __o); }}"
        text = text[:ends] + made + text[ends:]
    return text


def written(text: str, F) -> str:
    if "operator" not in text:
        return text
    text = _not_equal_beside(text, F)
    while True:
        bare = F._without_literals(text)
        found = _DEFAULTED.search(bare)
        if found is None:
            return text
        owner = None
        for head in F._CLASS_HEAD.finditer(bare):
            if head.end() <= found.start() < F._matching(bare, head.end() - 1):
                owner = head
        if owner is None:
            return text
        name = owner.group(2)
        inside = text[owner.end(): F._matching(bare, owner.end() - 1) - 1]
        own = _DEFAULTED.sub(";", _STATIC.sub(";", F._without_literals(inside)))
        names = F._members_declared(own)
        bases = F._bases_of(owner)
        taken = f"(const {name} &__o) const"
        told = _DEFAULTED.findall(F._without_literals(inside))
        equal = _steps(names, bases, lambda a, b: f"if (!({a} == {b})) return false; ")
        less = _steps(names, bases, lambda a, b: f"if ({a} < {b}) return true; if ({b} < {a}) return false; ")
        made = ""
        three = found.group(1) == "<=>"
        if not three or not any(one[0] == "==" for one in told) and not re.search(
            r"\boperator\s*==", own
        ):
            made += f"bool operator=={taken} {{ {equal}return true; }} "
            if not re.search(r"\boperator\s*!=", own):
                made += f"bool operator!={taken} {{ return !(*this == __o); }} "
        if three:
            made += (
                f"bool operator<{taken} {{ {less}return false; }} "
                f"bool operator>{taken} {{ return __o < *this; }} "
                f"bool operator<={taken} {{ return !(__o < *this); }} "
                f"bool operator>={taken} {{ return !(*this < __o); }} "
            )
        made += "\n" * text.count("\n", found.start(), found.end())
        text = text[: found.start()] + made + text[found.end():]
