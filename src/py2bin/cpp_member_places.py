"""A pointer to a member that is data: `int Point::*which = &Point::x;`.

It says where in an object the member is, and is written as a class that holds
that and reaches it:

    p.*which = 3; q->*which;      which.__of(p) = 3; which.__of(*q);

The place is kept one more than it is, so that none is nought as in C++. One to
a function is another thing, and is read elsewhere.
"""

from . import patterns as re

PREFIX = "__py2bin_place_"

_KIND = (
    r"(?:(?:const|volatile|unsigned|signed|long|short|struct)\s+)*[A-Za-z_]\w*"
    r"(?:\s*::\s*[A-Za-z_]\w*)*(?:\s*<[^;{}()]*>)?(?:\s*\*)*"
)
_SPELLED = re.compile(rf"(?<![\w.>])({_KIND})\s*\b([A-Za-z_]\w*)\s*::\s*\*(?!\s*\))")
_TAKEN = re.compile(r"(?<![\w)\]&])&\s*([A-Za-z_]\w*)\s*::\s*([A-Za-z_]\w*)\b(?!\s*(?:\(|::|<))")
_REACHED = re.compile(r"(\.|->)\s*\*\s*(\()?")
_A_NUMBERS_CAST = re.compile(
    r"\(\s*(?:(?:unsigned|signed|long|short|int|char|double|float|bool|size_t)\s*)+\)\s*$"
)
_NOT_A_KIND = frozenset("return else case new delete throw goto typename class template".split())


def _plain(kind: str) -> str:
    return re.sub(r"\s*([*&<>,])\s*", r"\1", " ".join(kind.split()))


def _written(name: str, kind: str, owner: str) -> str:
    return (
        f"struct {name} {{ long __at; {name}() : __at(0) {{}} explicit {name}(long __a) : __at(__a) {{}} "
        f"{kind} &__of(const {owner} &__o) const {{ return *({kind} *)((char *)&__o + __at - 1); }} "
        f"const {kind} &__of_fixed(const {owner} &__o) const {{ return *(const {kind} *)((char *)&__o + __at - 1); }} "
        f"bool operator==(const {name} &__o) const {{ return __at == __o.__at; }} "
        f"bool operator!=(const {name} &__o) const {{ return __at != __o.__at; }} "
        f"explicit operator bool() const {{ return __at != 0; }} }};\n"
    )


def _members(F, bare: str) -> "dict[str, tuple[int, dict[str, str], list[str]]]":
    """For each class: where it ends, the kind of each member, and its bases."""

    read = {}
    for head in F._CLASS_HEAD.finditer(bare):
        ends = F._matching(bare, head.end() - 1)
        level = F._at_its_own_level(bare[head.end(): ends - 1])
        kinds = {}
        for one in level.split(";"):
            one = re.sub(r"^\s*(?:(?:public|private|protected)\s*:\s*)+", "", one)
            said = re.match(rf"\s*({_KIND})\s*\b([A-Za-z_]\w*\s*(?:[=,{{].*)?)$", one, re.S)
            if said is None or re.match(r"\s*(?:static|using|typedef|friend)\b", one) or "(" in one.partition("=")[0]:
                continue
            for index, each in enumerate(F._split_arguments(said.group(2))):
                named = re.match(r"\s*(\**)\s*([A-Za-z_]\w*)", each)
                if named is not None:
                    first = said.group(1) if index == 0 else said.group(1).rstrip("* ")
                    kinds[named.group(2)] = _plain(first + named.group(1))
        bases = re.findall(r"[A-Za-z_]\w*", re.sub(r"\b(?:public|private|protected|virtual)\b", " ", head.group(3) or ""))
        read[head.group(2)] = (ends, kinds, bases)
    return read


def written_out(text: str, F) -> str:
    if "::" not in text or re.search(r"::\s*\*|&\s*[A-Za-z_]\w*\s*::", text) is None:
        return text
    bare = F._without_literals(text)
    classes = _members(F, bare)
    made: "dict[tuple[str, str], str]" = {}

    def called(kind: str, owner: str) -> str:
        return made.setdefault((_plain(kind), owner), f"{PREFIX}{len(made) + 1}")

    def owner_of(held: str, name: str) -> "tuple[str, str] | None":
        if held not in classes:
            return None
        _ends, kinds, bases = classes[held]
        if name in kinds:
            return held, kinds[name]
        return next((one for base in bases if (one := owner_of(base, name)) is not None), None)

    edits = []
    for one in _SPELLED.finditer(bare):
        if one.group(2) not in classes or one.group(1).split()[0] in _NOT_A_KIND or (
            F._inside_a_template_pattern(text, one.start())
        ):
            continue
        name = called(one.group(1), one.group(2))
        edits.append((one.start(), one.end(), name + " "))
        nothing = re.compile(r"\s*[A-Za-z_]\w*\s*=\s*(nullptr|NULL|0)\s*(?=[;,)])").match(bare, one.end())
        if nothing is not None:
            edits.append((nothing.start(1), nothing.end(1), f"{name}(0L)"))
    if not edits and re.search(r"(?:\.|->)\s*\*", bare) is None:
        return text
    for one in _TAKEN.finditer(bare):
        found = owner_of(one.group(1), one.group(2))
        if found is None or F._inside_a_template_pattern(text, one.start()):
            continue
        name = called(found[1], found[0])
        edits.append((
            one.start(), one.end(),
            f"{name}((long)((char *)&(({found[0]} *)16)->{one.group(2)} - (char *)16) + 1L)",
        ))
    if not made:
        return text
    ends = max(classes[owner][0] for _kind, owner in made)
    for start, end, fresh in sorted(edits, reverse=True):
        text = text[:start] + fresh + text[end:]
    # Each after the class it is for, and ahead of what uses it.
    for (kind, owner), name in made.items():
        bare = F._without_literals(text)
        head = next(one for one in F._CLASS_HEAD.finditer(bare) if one.group(2) == owner)
        after = bare.index(";", F._matching(bare, head.end() - 1)) + 1
        ahead = "" if not (used := re.search(rf"\b{name}\b", bare[:after])) else f"struct {name};\n"
        if ahead:
            raise F.CppTranslationError(
                "<c++>", F._line_of(text, used.start()),
                f"a pointer to a member of {owner} is used inside {owner} itself; py2bin writes "
                f"what holds one after the class",
            )
        text = f"{text[:after]}\n{_written(name, kind, owner)}{text[after:]}"
    at = 0
    while True:
        bare = F._without_literals(text)
        one = _REACHED.search(bare, at)
        if one is None:
            return text
        at = one.end()
        if one.group(2):
            stop = F._closing_paren(bare, one.start(2)) + 1
            begin = one.start(2)
        else:
            begin = one.end()
            path = re.compile(r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[[^\[\]]*\])*").match(bare, begin)
            if path is None:
                continue
            stop = path.end()
        which = text[begin:stop].strip()
        kind = re.sub(r"\b(?:const|struct)\b|[&\s]", "", F._deduced_type(which, text, one.start()) or "")
        if not kind.startswith(PREFIX):
            continue
        receiver = F._receiver_before(bare, one.start()).strip()
        start = bare.rfind(receiver, 0, one.start()) if receiver else -1
        if start < 0:
            continue
        reached = text[start: one.start()].strip()
        if one.group(1) == "->":
            reached = f"*{reached}"
        fixed = F._how_it_is_held(reached, bare, start)[0]
        fresh = f"{which}.{'__of_fixed' if fixed else '__of'}({reached})"
        around = re.compile(r"\s*\)").match(bare, stop)
        ahead = bare[:start].rstrip()
        # What stands in front of the parentheses: a name would be called.
        free = ahead.endswith("(") and (
            re.search(r"[\w\])>]\s*$", ahead[:-1]) is None or _A_NUMBERS_CAST.search(ahead[:-1]) is not None
        )
        if around is not None and free:
            # `(p.*which).size()`, whose parentheses only the `.*` needs.
            start, stop = len(ahead) - 1, around.end()
        text = text[:start] + fresh + text[stop:]
        at = start
