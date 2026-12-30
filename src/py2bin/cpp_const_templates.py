"""Two function templates that differ in one `const` of what they take.

    template <class T> int f(T *p);    template <class T> int f(const T *p);

C has one type for both, so the second is given a name of its own and each call
is pointed at the one C++ picks: by whether what is handed over is const, or for
a pointer whether what it reaches is.
"""

from . import patterns as re
from .cpp_template_operators import _LEVEL, _Tokens

_FIXED = "__fixed"
_HEAD = re.compile(
    r"\btemplate\s*<([^<>]*)>\s*((?:(?:inline|static|constexpr)\s+)*[A-Za-z_][^;{}()]*?[\s*&])([A-Za-z_]\w*)\s*\("
)


def _plain(kind: str) -> str:
    return re.sub(r"\bconst\b|\s", "", kind)


def _type_of(part: str) -> str:
    """A parameter without the name it is given."""

    part = part.split("=")[0].strip()
    return re.sub(r"(?<=[\s*&])[A-Za-z_]\w*\s*$", "", part) if re.search(r"[\s*&>][A-Za-z_]\w*$", part) else part


def _is_fixed(F, text: str, bare: str, value: str, at: int, pointer: bool) -> "bool | None":
    """Whether the form taking a `const` is the one meant, or None."""

    value = value.strip()
    while value.startswith("(") and F._closing_paren(value, 0) == len(value) - 1:
        value = value[1:-1].strip()
    literal = re.match(r"(?:u8|[uUL])?[\"']", value) is not None
    tokens = _Tokens(value)
    split = next(
        (
            index for index, (word, _start, _end) in enumerate(tokens.all)
            if word in _LEVEL and tokens.between(index) and not any(
                opened < index < tokens.pair.get(opened, 0)
                for opened in range(index) if tokens.all[opened][0] in ("(", "[", "{")
            )
        ), None,
    )
    if pointer:
        if literal:
            return True
        if split is not None:
            if tokens.all[split][0] not in ("+", "-"):
                return None
            return _is_fixed(F, text, bare, value[: tokens.all[split][1]], at, True)
        return F._how_it_is_held(value, bare, at)[1]
    if literal or split is not None or re.match(r"\.?\d|[-!~]|(?:true|false|nullptr|this)\b", value):
        return True
    if value.endswith(")"):
        opened = F._paren_opening(value, len(value) - 1)
        called = re.search(r"([A-Za-z_]\w*)\s*(?:<[^;{}()]*>)?\s*$", value[:opened])
        if called is None:
            return None
        if called.group(1) in ("move", "forward"):
            return None
        said = F._answers_spelled(called.group(1), bare)
        if said and not any("&" in one for one in said):
            return True
        if not said:
            return True if called.group(1) in F._CLASS_NAMES else None
    return F._how_it_is_held(value, bare, at)[0]


def told_apart(text: str, F) -> str:
    if text.count("template") < 2:
        return text
    bare = F._without_literals(text)
    seen: "dict[str, list[tuple]]" = {}
    for one in _HEAD.finditer(bare):
        if F._depth_at(bare, one.start()) != 0:
            continue
        shut = F._closing_paren(bare, one.end() - 1)
        if shut < 0:
            continue
        listed = [_type_of(each) for each in F._split_arguments(bare[one.end(): shut]) if each.strip()]
        seen.setdefault(one.group(3), []).append((one, shut, listed))
    renamed: "dict[str, tuple[int, bool, int]]" = {}
    edits: "list[tuple[int, int, str]]" = []
    for name, forms in seen.items():
        by_shape: "dict[tuple, list]" = {}
        for form in forms:
            order = {
                each.strip().split()[-1]: f"__{index}"
                for index, each in enumerate(form[0].group(1).split(",")) if each.strip()
            }
            shape = tuple(
                re.sub(r"[A-Za-z_]\w*", lambda word: order.get(word.group(), word.group()), each)
                for each in form[2]
            )
            by_shape.setdefault(tuple(map(_plain, shape)), []).append((form, shape))
        for pair in by_shape.values():
            if len({tuple(re.sub(r"\s", "", each) for each in shape) for _form, shape in pair}) != 2:
                continue
            first = pair[0]
            second = next(one for one in pair if one[1] != first[1])
            differ = [
                index for index, (a, b) in enumerate(zip(first[1], second[1]))
                if ("const" in a.split()) != ("const" in b.split()) or a.count("const") != b.count("const")
            ]
            if len(differ) != 1 or len(forms) != len(pair):
                continue
            where = differ[0]
            kind = first[1][where]
            if not kind.rstrip().endswith(("*", "&")) or "&&" in kind or kind.count("*") > 1:
                continue
            for form, shape in pair:
                if "const" in shape[where]:
                    edits.append((form[0].start(3), form[0].end(3), name + _FIXED))
            renamed[name] = (where, kind.rstrip().endswith("*"), len(first[0][2]))
    if not renamed:
        return text
    heads = {one[0].start(3) for forms in seen.values() for one in forms}
    spans = F._pattern_spans(bare)
    for name, (where, pointer, many) in renamed.items():
        if any(
            F._depth_at(bare, one.start()) == 0 and one.start() not in heads
            and re.search(r"[\w*&>]\s*$", bare[: one.start()])
            for one in re.finditer(rf"(?<![\w.>:]){name}\s*\(", bare)
        ):
            # One that is no template beside them, which C++ may prefer.
            edits = [each for each in edits if text[each[0]: each[1]] != name]
            continue
        for call in re.finditer(rf"(?<![\w.>]){name}\s*(<[^;{{}}()]*>\s*)?\(", bare):
            if call.start() in heads:
                continue
            shut = F._closing_paren(bare, call.end() - 1)
            given = F._split_arguments(text[call.end(): shut])
            if len(given) != many:
                continue
            fixed = None if any(start < call.start() < end for start, end in spans) else (
                _is_fixed(F, text, bare, given[where], call.start(), pointer)
            )
            if fixed is None:
                raise F.CppTranslationError(
                    "<c++>", F._line_of(text, call.start()),
                    f"two templates called {name}() differ only in a `const` of what they "
                    f"take, and whether `{given[where].strip()}` is const was not read; give "
                    f"one of them another name",
                )
            if fixed:
                edits.append((call.start(), call.start() + len(name), name + _FIXED))
    for start, end, fresh in sorted(edits, reverse=True):
        text = text[:start] + fresh + text[end:]
    return text
