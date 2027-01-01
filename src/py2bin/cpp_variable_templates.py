"""A constant for each type, some of them written for certain types.

    template <class T> constexpr bool is_vec = false;
    template <class T> constexpr bool is_vec<std::vector<T>> = true;
    template <int... I> constexpr int sum = (I + ... + 0);

Each is a class template with the constant in it, and a class template is
what the rest of the translator chooses a form of: `is_vec<X>` is
`is_vec__py2bin_constant<X>::value`. One with a single form and no list of
parameters is its value, and is written where it is used instead.
"""

from . import patterns as re

SUFFIX = "__py2bin_constant"
_REST = re.compile(
    r"\s*((?:(?:inline|static|constexpr|const)\s+)+)([A-Za-z_][\w\s*:]*?(?:<[^;{}()=]*>)?[\s*]*)(?<![\w$])([A-Za-z_]\w*)\s*(<)?"
)


def as_classes(text: str, F) -> str:
    if "template" not in text:
        return text
    bare = F._without_literals(text)
    found: "dict[str, list[tuple]]" = {}
    for head in re.finditer(r"(?<![\w$])template\s*<", bare):
        shut = F._closing_angle(bare, head.end() - 1)
        rest = _REST.match(bare, shut + 1) if shut > 0 else None
        if rest is None or not re.search(r"\bconst(?:expr)?\b", rest.group(1)):
            continue
        at, written = rest.end(3), ""
        if rest.group(4):
            closing = F._closing_angle(bare, rest.end(4) - 1)
            if closing < 0:
                continue
            at, written = closing + 1, text[rest.start(4): closing + 1]
        given = re.compile(r"\s*(?:=(?!=)|(?=\{))\s*").match(bare, at)
        if given is None or F._depth_at(bare, head.start()) != 0:
            continue
        ends = F._end_of_statement(bare, given.end())
        if ends < 0:
            continue
        value = text[given.end(): ends - 1].strip()
        if value.startswith("{"):
            value = value[1:-1].strip() or "0"
        found.setdefault(rest.group(3), []).append(
            (head.start(), ends, text[head.start(): shut + 1], rest.group(2).strip(), written, value)
        )
    chosen = {
        name: forms for name, forms in found.items()
        if len(forms) > 1 or "..." in forms[0][2]
    }
    if not chosen:
        return text
    edits = []
    for name, forms in chosen.items():
        for start, ends, head, kind, written, value in forms:
            kind = re.sub(r"\bconst\b", " ", kind).strip()
            edits.append((
                start, ends,
                f"{head} struct {name}{SUFFIX}{written} {{ static constexpr {kind} value = {value}; }};"
                + "\n" * text.count("\n", start, ends),
            ))
    for start, ends, fresh in sorted(edits, reverse=True):
        text = text[:start] + fresh + text[ends:]
    for name in chosen:
        at = 0
        while True:
            use = re.compile(rf"(?<![.\w>$])(?<!struct ){re.escape(name)}\s*<").search(bare := F._without_literals(text), at)
            if use is None:
                break
            at = use.end()
            closing = F._closing_angle(bare, use.end() - 1)
            if closing > 0:
                text = f"{text[:use.start()]}{name}{SUFFIX}<{text[use.end(): closing]}>::value{text[closing + 1:]}"
                at = use.end() + len(SUFFIX)
    return text
