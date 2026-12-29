"""Which declaration a name in a C++ text refers to, from where it stands.

`auto half = height / 2;` is a `double` where `height` is one, whatever a
struct above calls a member of its own and whatever another function calls a
parameter. So a name is not searched for: the text is read outward from the
place that uses it - the statements ahead of it in its block, the head that
block belongs to, the block around that, a lambda's captures, the function's
parameters - and the first declaration met is the one.

What is read is a text with its literals blanked, position for position.
Nothing here knows what a type means; the answer is how it was spelled.
"""

from __future__ import annotations

import re

_BRACKET = re.compile(r"[(){}\[\]]")

#: Words that open a statement and never a declaration.
_NOT_DECLARING = frozenset(
    "return delete throw goto case new else do typedef using break continue "
    "sizeof co_return co_yield co_await not and or operator template friend "
    "public private protected default if while for switch try catch this "
    "true false nullptr namespace asm static_assert".split()
)
_CONTROLS = frozenset("for if while switch catch constexpr".split())
_AFTER_A_HEAD = frozenset(
    "const volatile noexcept override final mutable constexpr try".split()
)

_ANGLES = (
    r"\s*<(?![<=])(?:[^<>;{}]|->|<(?:[^<>;{}]|->|<(?:[^<>;{}]|->|<(?:[^<>;{}]|->)*>)*>)*>)*>"
)
#: The words of a type the language has a name for, which any number of may
#: stand together, against the one name of any other.
_FUNDAMENTAL = (
    r"unsigned|signed|long|short|int|char|double|float|bool|void|_Bool|auto"
    r"|wchar_t|char8_t|char16_t|char32_t"
)
_TYPE = re.compile(
    r"\s*("
    r"(?:(?:const|volatile|static|constexpr|mutable|register|thread_local|inline"
    r"|extern|typename|struct|class|union|enum)\b\s*)*"
    rf"(?:(?:(?:{_FUNDAMENTAL}|const|volatile)\b\s*)*\b(?:{_FUNDAMENTAL})\b"
    rf"|(?:::\s*)?[A-Za-z_]\w*(?:{_ANGLES})?(?:\s*::\s*[A-Za-z_]\w*(?:{_ANGLES})?)*)"
    r"(?:\s*\b(?:const|volatile)\b)*"
    r")"
)

_LABELS = re.compile(
    r"\s*(?:(?:case\b[^:;]*|default|[A-Za-z_]\w*)\s*:(?!:)\s*)+"
)
_AN_EARLIER_DECLARATOR = re.compile(
    r"\s*(?:[*&]|const\b|volatile\b|\s)*[A-Za-z_]\w*\s*(?:\[\s*\]\s*)*"
    r"(?:=(?!=).*|\(\s*\)\s*|\{\s*\}\s*|:\s*\w+\s*)?$",
    re.S,
)
_A_CLASS_HEAD = re.compile(
    r"\b(struct|class|union|enum|namespace)\b(?:\s+(?:struct|class)\b)?"
    r"(?:\s*(?:alignas|__declspec|__attribute__)\s*\([^{};]*\))*"
    rf"\s*((?:[A-Za-z_]\w*\s*::\s*)*[A-Za-z_]\w*)?(?:{_ANGLES})?"
    r"(?:\s+final)?\s*(?::(?!:)[^;{}()]*)?$"
)
_TRAILING_RESULT = re.compile(
    r"\)\s*(?:(?:mutable|const|noexcept|constexpr)\b\s*)*->\s*[^(){};]*$"
)
_A_WORD_AT_THE_END = re.compile(r"[A-Za-z_]\w*$")
_AN_OPERATOR_AT_THE_END = re.compile(r"\boperator\s*(?:\(\s*\)|\[\s*\]|[^\w\s(]+|\s[\w\s*&:]+)\s*$")


class Seen:
    """A declaration in sight: how its type is spelled, and what is on the name."""

    __slots__ = ("spelled", "stars", "dimensions", "referenced", "at", "value", "owner")

    def __init__(self, spelled, stars=0, dimensions=0, referenced=False, at=-1, value=None):
        self.spelled = spelled
        self.stars = stars
        self.dimensions = dimensions
        self.referenced = referenced
        self.at = at
        #: Where what an `auto` is given stands, as (start, end); None where
        #: it is given nothing this can point at.
        self.value = value


def _brackets_before(code: str, at: int):
    """Each bracket ahead of `at`, the nearest first."""

    end = at
    while end > 0:
        start = max(0, end - 2048)
        window = [(one.start(), one.group()) for one in _BRACKET.finditer(code, start, end)]
        yield from reversed(window)
        end = start


def _opener_of(code: str, closer: int) -> int:
    """Where the bracket closed at `closer` was opened, or -1."""

    depth = 1
    for at, char in _brackets_before(code, closer):
        if char in ")]}":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return at
    return -1


def _back_to_text(code: str, at: int) -> int:
    """The index of the last character ahead of `at` that is not a space."""

    at -= 1
    while at >= 0 and code[at] in " \t\r\n\\":
        at -= 1
    return at


def within(code: str, before: int) -> int:
    """The place to look from, for one asked at `before`.

    A function's text handed over whole is asked about from its end, which is
    past the brace that closes it: what is meant is inside it.
    """

    if before < len(code):
        return before
    last = _back_to_text(code, len(code))
    if last < 0 or code[last] != "}":
        return len(code)
    opened = _opener_of(code, last)
    if opened < 0:
        return len(code)
    heads, _outward, ends = _what_opens(code, opened)
    if ends is not None and ends[0] == "function":
        return last
    # `{ ... }` and nothing in front of it: a body on its own.
    return last if heads is not None and _back_to_text(code, opened) < 0 else len(code)


class _Region:
    """One stretch of text in sight, with what is closed inside it."""

    __slots__ = ("kind", "start", "end", "closed")

    def __init__(self, kind: str, start: int, end: int, closed=()):
        self.kind = kind
        self.start = start
        self.end = end
        self.closed = closed


def _closed_inside(code: str, start: int, end: int) -> "list[tuple[int, int]]":
    """The outermost bracketed stretches of `code[start:end]`, in order."""

    found = []
    depth = 0
    opened = 0
    for one in _BRACKET.finditer(code, start, end):
        if one.group() in "([{":
            if depth == 0:
                opened = one.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                found.append((opened, one.start()))
    return found


_AN_ELSE = re.compile(r"\s*(else)\b")


def _closer_of(code: str, opened: int) -> int:
    """Where the bracket opened at `opened` is closed, or the text's end."""

    depth = 0
    for one in _BRACKET.finditer(code, opened):
        depth += 1 if one.group() in "([{" else -1
        if depth == 0:
            return one.start()
    return len(code)


def _the_if_of(code: str, other: int) -> "tuple[int, int]":
    """The `if` an `else` at `other` belongs to: (its parenthesis, its start).

    Read back over the one statement between them, whatever that is: a
    block, a line, a loop with either, another `if` with an `else` of its
    own. (-1, -1) where that is not to be read.
    """

    at = other
    first = True
    while True:
        last = _back_to_text(code, at)
        if last < 0:
            return -1, -1
        char = code[last]
        if char in ")]}":
            if char == "}" and not first:
                # The end of the statement ahead of this one.
                return -1, -1
            opened = _opener_of(code, last)
            if opened < 0:
                return -1, -1
            word = _word_before(code, opened)
            starts = _back_to_text(code, opened) - len(word) + 1
            if char == ")" and word in ("if", "constexpr"):
                if word == "constexpr":
                    starts = code.rfind("if", 0, starts)
                return opened, starts
            if char == "}" and word == "else":
                _within, starts = _the_if_of(code, starts)
                if starts < 0:
                    return -1, -1
                at, first = starts, False
                continue
            at, first = opened, False
            continue
        if char in "{:" or char == ";" and not first:
            return -1, -1
        word = _word_before(code, at)
        if word == "else":
            # `if (a) if (b) x; else y; else z;`
            _within, starts = _the_if_of(code, last - 3)
            if starts < 0:
                return -1, -1
            at, first = starts, False
            continue
        at, first = last - len(word) + 1 if word else last, False


def regions(code: str, before: int):
    """What is in sight from `before`, nearest first.

    The last thing answered is where the function around it is named, as
    ("function", index of its parameters' parenthesis), or the class whose
    body holds `before` directly, as ("class", name); neither where the text
    is at the level of the file.
    """

    closed: "list[tuple[int, int]]" = []
    edge = before
    depth = 0
    shut = -1
    skip_to = -1
    for at, char in _brackets_before(code, before):
        if skip_to >= 0:
            if at >= skip_to:
                continue
            skip_to = -1
        if char in ")]}":
            if depth == 0:
                shut = at
            depth += 1
            continue
        if depth:
            depth -= 1
            if depth == 0:
                closed.append((at, shut))
            continue
        # Nothing ahead of `before` closes this one: it holds what is asked.
        if char == "(":
            word = _word_before(code, at)
            if word in _CONTROLS:
                yield _Region("head:" + word, at + 1, edge, closed[::-1])
            edge = at
            closed = []
            continue
        if char == "[":
            edge = at
            closed = []
            continue
        heads, outward, ends = _what_opens(code, at)
        if heads is None:
            # A list of values: nothing is declared in it.
            edge = at
            closed = []
            continue
        block = _Region("block", at + 1, edge, closed[::-1])
        # `for (auto &one : all) use(one);` - no braces, and the head is in
        # sight of the one statement that follows it.
        begun = block.start + _flat(code, block).rfind(";") + 1
        for opened, shut in closed:
            if opened < begun:
                break
            if code[opened] == "(":
                word = _word_before(code, opened)
                if word in _CONTROLS:
                    yield _Region("head:" + word, opened + 1, shut, _closed_inside(code, opened + 1, shut))
        other = _AN_ELSE.match(code, begun, edge)
        while other is not None:
            opened, starts = _the_if_of(code, other.start(1))
            if opened < 0:
                break
            shut = _closer_of(code, opened)
            yield _Region("head:if", opened + 1, shut, _closed_inside(code, opened + 1, shut))
            # `if (a) ... else if (b) ... else`: the first one's as well.
            ahead = _back_to_text(code, starts)
            word = _word_before(code, starts)
            other = _AN_ELSE.match(code, ahead - 3) if word == "else" else None
        yield block
        for one in heads:
            yield one
        if ends is not None:
            yield ends
            return
        edge = outward
        closed = []
        skip_to = outward


def _word_before(code: str, at: int) -> str:
    last = _back_to_text(code, at)
    found = _A_WORD_AT_THE_END.search(code, max(0, last - 64), last + 1)
    return found.group() if found is not None else ""


def _what_opens(code: str, brace: int):
    """What the `{` at `brace` belongs to.

    Answered as (the heads in sight inside it, where the text around it goes
    on, what ends the walk). The heads are None for a list of values.
    """

    at = brace
    window = code[max(0, brace - 700): brace]
    cut = max(window.rfind(";"), window.rfind("{"), window.rfind("}"))
    kind = _A_CLASS_HEAD.search(window, cut + 1)
    if kind is not None:
        if kind.group(1) == "enum":
            return None, brace, None
        if kind.group(1) == "namespace":
            return [], brace, ("file", "")
        name = (kind.group(2) or "").split("::")[-1].strip()
        return [], brace, ("class", name)
    while True:
        last = _back_to_text(code, at)
        if last < 0:
            return [], at, None
        char = code[last]
        if char == ")":
            opened = _opener_of(code, last)
            if opened < 0:
                return [], at, None
            ahead = _back_to_text(code, opened)
            word = _word_before(code, opened)
            inside = _Region("", opened + 1, last, _closed_inside(code, opened + 1, last))
            if word in ("noexcept", "alignas", "__attribute__", "__declspec", "decltype"):
                at = ahead - len(word) + 1
                continue
            if word in _CONTROLS:
                start = ahead - len(word) + 1
                if word == "constexpr":
                    word, start = "if", code.rfind("if", 0, start)
                inside.kind = "head:" + word
                return [inside], start, None
            if ahead >= 0 and code[ahead] == "]":
                # A lambda, its captures ahead of its parameters.
                inside.kind = "parameters"
                took = _opener_of(code, ahead)
                if took < 0:
                    return [inside], opened, None
                return (
                    [inside, _Region("captures", took + 1, ahead, _closed_inside(code, took + 1, ahead))],
                    took,
                    None,
                )
            if ahead >= 0 and code[ahead] == ">":
                # `[]<typename T>(T v) {`, or a base built by its template's
                # name: `: P<int>(a, b) {`.
                angle = code.rfind("<", 0, ahead)
                before_it = _back_to_text(code, angle) if angle >= 0 else -1
                if before_it >= 0 and code[before_it] == "]":
                    inside.kind = "parameters"
                    took = _opener_of(code, before_it)
                    return [inside], took if took >= 0 else opened, None
                word = _word_before(code, angle) if angle >= 0 else ""
                ahead = before_it
            named = ahead - len(word) + 1 if word else ahead + 1
            sign = _back_to_text(code, named)
            while word and sign >= 1 and code[sign] == ":" and code[sign - 1] == ":":
                # `Base::Base(...)`, `ns::Base(a)`.
                more = _word_before(code, sign - 1)
                if not more:
                    break
                named = _back_to_text(code, sign - 1) - len(more) + 1
                sign = _back_to_text(code, named)
            if word and sign >= 0 and (
                code[sign] == "," or (code[sign] == ":" and code[sign - 1] != ":")
            ):
                # One of a constructor's members: on to the one ahead of it,
                # or to the parenthesis its parameters close with.
                at = sign
                continue
            if word in _NOT_DECLARING and word != "operator" or not (
                word or _AN_OPERATOR_AT_THE_END.search(code, max(0, opened - 80), opened)
            ):
                return None, brace, None
            inside.kind = "parameters"
            return [inside], named, ("function", opened)
        if char == "}":
            # `b{2} {`: one of a constructor's members again - or the block
            # before this one.
            opened = _opener_of(code, last)
            word = _word_before(code, opened) if opened >= 0 else ""
            if word and word not in _AFTER_A_HEAD and word not in ("else", "do"):
                named = _back_to_text(code, opened) - len(word) + 1
                sign = _back_to_text(code, named)
                if sign >= 0 and (
                    code[sign] == "," or (code[sign] == ":" and code[sign - 1] != ":")
                ):
                    at = sign
                    continue
            return [], brace, None
        if char == "]":
            took = _opener_of(code, last)
            ahead = _back_to_text(code, took) if took >= 0 else -1
            if ahead >= 0 and (code[ahead].isalnum() or code[ahead] in "_])"):
                word = _word_before(code, took)
                if word not in ("return",):
                    return None, brace, None  # `int t[] {1, 2}`
            return (
                [_Region("captures", took + 1, last, _closed_inside(code, took + 1, last))],
                took,
                None,
            )
        if char.isalnum() or char in "_>*&":
            word = _word_before(code, at)
            if word in _AFTER_A_HEAD:
                at = last - len(word) + 1
                if word == "try" and code[_back_to_text(code, at)] in ";{}:":
                    return [], at, None
                continue
            if word in ("else", "do"):
                # An `else` stays in what is read next: the heads of the
                # `if` it belongs to are in sight as well.
                return [], last + 1 if word == "else" else last - len(word) + 1, None
            result = _TRAILING_RESULT.search(code, max(0, at - 300), at)
            if result is not None:
                at = result.start() + 1
                continue
            return None, brace, None
        if char in "=,([?":
            return None, brace, None
        if char == ":" and at != brace:
            return [], at, None
        return [], brace, None


def _flat(code: str, region: _Region) -> str:
    """The region with what is inside its brackets blanked, the same length.

    A block that is a statement of its own reads as the `;` it is as good as.
    """

    pieces = []
    at = region.start
    for opened, shut in region.closed:
        if opened < region.start or shut >= region.end + 1:
            continue
        pieces.append(code[at: opened])
        inside = " " * (shut - opened - 1)
        if code[opened] == "{" and _a_block(code, opened):
            pieces.append(";" + inside + (";" if shut > opened else ""))
        else:
            pieces.append(code[opened] + inside + code[shut])
        at = shut + 1
    pieces.append(code[at: region.end])
    return "".join(pieces)


def _a_block(code: str, brace: int) -> bool:
    """Whether the `{` here opens statements that stand on their own."""

    last = _back_to_text(code, brace)
    if last < 0:
        return True
    char = code[last]
    if char in ";{}:":
        return True
    if char == ")":
        opened = _opener_of(code, last)
        ahead = _back_to_text(code, opened) if opened >= 0 else -1
        return not (ahead >= 0 and code[ahead] in "]>")
    word = _word_before(code, brace)
    if word in ("else", "do", "try"):
        return True
    window = code[max(0, brace - 300): brace]
    cut = max(window.rfind(";"), window.rfind("{"), window.rfind("}"))
    return _A_CLASS_HEAD.search(window, cut + 1) is not None


def _split_type(text: str) -> "tuple[str, int] | None":
    """The type a declaration begins with, and where it ends."""

    found = _TYPE.match(text)
    if found is None or not found.group(1).strip():
        return None
    words = found.group(1).split()
    if not words or words[0] in _NOT_DECLARING:
        return None
    return found.group(1).strip(), found.end()


def _read_declaration(code: str, flat: str, start: int, at: int, name: str, offset: int):
    """The declaration that names `name` at `at`, if the statement is one.

    `start` and `at` index `flat`; `offset` is where `flat` begins in `code`.
    """

    label = _LABELS.match(flat, start, at)
    if label is not None and "?" not in flat[start: label.end()]:
        start = label.end()
    ahead = flat[start: at]
    taken = _split_type(ahead + name)
    if taken is None:
        return None
    spelled, ends = taken
    if ends > len(ahead):
        return None
    if not re.sub(r"\b(?:const|volatile|static|constexpr|mutable|register|thread_local|inline|extern|typename|struct|class|union|enum)\b", " ", spelled).strip():
        return None
    parts = ahead[ends:].split(",")
    if any(not _AN_EARLIER_DECLARATOR.match(one) for one in parts[:-1]):
        return None
    sign = re.fullmatch(r"\s*((?:[*&]|const\b|volatile\b|\s)*)", parts[-1], re.S)
    if sign is None:
        return None
    if len(parts) == 1 and not ahead[ends:] and not re.search(r"[\s>]$", ahead):
        return None
    began = offset + start
    opened = re.match(r"\s*", flat[start:]).end()
    exact = code[began + opened: began + opened + len(spelled)]
    return exact, sign.group(1).count("*"), "&" in sign.group(1)


def _dimensions(code: str, at: int) -> int:
    """How many `[...]` follow the name that ends at `at`."""

    found = 0
    while True:
        while at < len(code) and code[at] in " \t\r\n":
            at += 1
        if at >= len(code) or code[at] != "[":
            return found
        depth = 0
        for one in _BRACKET.finditer(code, at):
            depth += 1 if one.group() in "([{" else -1
            if depth == 0:
                at = one.end()
                break
        else:
            return found
        found += 1


def _until(flat: str, at: int, marks: str) -> int:
    """The first of `marks` in `flat` from `at` on, or its end."""

    return min((one for one in (flat.find(mark, at) for mark in marks) if one >= 0), default=len(flat))


def _in_region(code: str, region: _Region, name: str) -> "Seen | None":
    found = [
        one for one in re.finditer(rf"(?<![\w.])(?<!->)(?<!::){re.escape(name)}(?!\w)", code[region.start: region.end])
    ]
    if not found:
        return None
    flat = _flat(code, region)
    if region.kind == "captures":
        given = re.search(rf"(?:^|,)\s*&?\s*{re.escape(name)}\s*=(?!=)", flat)
        if given is None:
            return None
        ends = _until(flat, given.end(), ",")
        return Seen("auto", at=region.start + given.start(),
                    value=(region.start + given.end(), region.start + ends))
    # A structured binding: declared, as what only its initialiser says.
    for one in re.finditer(r"\bauto\b\s*(?:const\b\s*)?&{0,2}\s*\[", flat):
        shut = code.find("]", region.start + one.end())
        named = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", code[region.start + one.end(): shut])
        if named is not None:
            return Seen("auto", at=region.start + one.end() + named.start())
    if region.kind == "parameters":
        start = 0
        depth = 0
        for index, char in enumerate(flat + ","):
            if char == "<":
                depth += 1
            elif char == ">" and flat[index - 1: index] != "-":
                depth = max(0, depth - 1)
            elif char == "," and not depth:
                part = flat[start: index]
                named = re.search(
                    rf"(?<![\w.])(?<!::){re.escape(name)}\s*(?:\[\s*\]\s*)*(?:=(?!=).*)?$", part, re.S
                )
                if named is not None:
                    read = _read_declaration(code, flat, start, start + named.start(), name, region.start)
                    if read is not None:
                        at = region.start + start + named.start()
                        return Seen(read[0], read[1], _dimensions(code, at + len(name)), read[2], at)
                start = index + 1
        return None
    heads = region.kind.partition(":")[2]
    first_part = _until(flat, 0, ";") if heads == "for" else len(flat)
    for one in reversed(found):
        at = one.start()
        if flat[at: at + len(name)] != name:
            continue  # inside a bracket that is closed
        after = at + len(name)
        while after < len(flat) and flat[after] in " \t\r\n":
            after += 1
        follows = flat[after: after + 2]
        if follows[:1] == "=" and follows[1:2] == "=":
            continue
        if follows[:1] == ":" and follows[1:2] == ":":
            continue
        if heads in ("if", "while", "switch"):
            if follows[:1] not in ("=", "{"):
                continue
        elif heads == "for":
            if at > first_part or follows[:1] not in ("=", ";", ",", "(", "{", ":", "["):
                continue
        elif heads == "catch":
            if follows.strip():
                continue
        elif follows[:1] not in ("=", ";", ",", "(", "{", "[", ":"):
            continue
        start = flat.rfind(";", 0, at) + 1
        read = _read_declaration(code, flat, start, at, name, region.start)
        if read is None:
            continue
        spelled, stars, referenced = read
        value = None
        if follows[:1] == "=" and re.search(r"\bauto\b", spelled):
            ends = _until(flat, after, ";,")
            value = (region.start + after + 1, region.start + ends)
        return Seen(
            spelled, stars, _dimensions(code, region.start + at + len(name)), referenced,
            region.start + at, value,
        )
    return None


def file_level(code: str) -> str:
    """The text with what every bracket holds blanked, the same length.

    What is left is what the file declares: a function's body and a class's
    each read as the end of a statement.
    """

    return _flat(code, _Region("block", 0, len(code), _closed_inside(code, 0, len(code))))


def at_file_level(name: str, code: str, level: str, before: int) -> "Seen | None":
    """The variable `name` the file declares ahead of `before`, or after it."""

    after = None
    best = None
    for one in re.finditer(rf"(?<![\w.])(?<!->)(?<!::){re.escape(name)}(?!\w)", level):
        at = one.start()
        follows = re.compile(r"\s*(==|::|[=;,{\[])?").match(level, one.end()).group(1)
        if follows not in ("=", ";", ",", "{", "["):
            continue
        read = _read_declaration(code, level, level.rfind(";", 0, at) + 1, at, name, 0)
        if read is None:
            continue
        spelled, stars, referenced = read
        value = None
        if follows == "=" and re.search(r"\bauto\b", spelled):
            begins = level.index("=", one.end()) + 1
            value = (begins, _until(level, begins, ";,"))
        found = Seen(spelled, stars, _dimensions(code, one.end()), referenced, at, value)
        if at < before:
            best = found
        elif after is None:
            after = found
    return best or after


def in_sight(name: str, code: str, before: int):
    """The declaration `name` means at `before`, looked for up to the function.

    Answered as (what was found or None, what the walk ended at): the second
    is ("function", index) or ("class", name), or None at the file's level.
    """

    ended = None
    for region in regions(code, before):
        if isinstance(region, tuple):
            ended = region
            break
        seen = _in_region(code, region, name)
        if seen is not None:
            return seen, None
    return None, ended


def _bodies_of(code: str, owner: str, F):
    """(where the parameters open, where they close, the body's braces) of each
    method of a class, written in it or outside."""

    from .cpp_plainer import _where_the_body_opens
    from .cpp_shapes import _members_of

    opened = []
    for head in F._heads_of(code, owner):
        for begins, ends in _members_of(code, head.end(), F._matching(code, head.end() - 1) - 1, F):
            paren = code.find("(", begins, ends)
            if paren >= 0 and re.compile(r"\boperator\s*$").search(code, begins, paren):
                paren = code.find("(", paren + 1, ends)
            if paren >= 0:
                opened.append(paren)
    for method in re.finditer(
        rf"(?<![\w>]){re.escape(owner)}\s*(?:<[^;{{}}()<>]*>\s*)?::\s*~?(?:operator\s*\(\s*\)|operator[^;{{}}()\w]+|\w+)\s*\(",
        code,
    ):
        opened.append(method.end() - 1)
    for paren in opened:
        shut = F._closing_paren(code, paren)
        body = _where_the_body_opens(code, shut + 1, F) if shut > 0 else -1
        if body < 0 or ";" in code[shut: body]:
            continue
        yield paren, shut, body, F._matching(code, body)


def names_reached(text: str, owner: str, F, but=None) -> "set[str]":
    """The members and methods of a class and of what it is derived from.

    Less what `but` answers of each class, where the class itself has it.
    """

    found: "set[str]" = set()
    waiting, seen = [owner], set()
    while waiting:
        one = waiting.pop()
        head = F._class_body_of(text, one)
        if one in seen or head is None:
            continue
        seen.add(one)
        without = (but(text, one) if but else set()) - found
        found |= F._names_of_class(text, one) or {
            name for name, _kind in F._members_declared(
                text[head.end(): F._matching(text, head.end() - 1) - 1]
            )
        }
        found -= without
        waiting += [base.split("<")[0].strip() for base in F._bases_of(head)]
    return found


def _references_of(code: str, owner: str, F) -> "list[str]":
    """The members of a class that are references."""

    head = F._class_body_of(code, owner)
    if head is None:
        return []
    inside = F._at_its_own_level(code[head.end(): F._matching(code, head.end() - 1) - 1])
    return re.findall(r"[\w>*]\s*&\s*([A-Za-z_]\w*)\s*;", inside)


def _where_a_parameter_is(
    name: str, code: str, paren: int, shut: int, body: int, ends: int
) -> "list[int]":
    """Each place a method says the name of its parameter `name`."""

    from .cpp_braced_members import entries

    alone = re.compile(rf"(?<![\w.])(?<!->)(?<!::){name}\b(?!\s*::)")
    given = re.compile(rf"[\w>*&\s]{name}\s*(?=[,=)\[])").search(code, paren, shut + 1)
    if given is None:
        return []
    found = [given.start() + 1]
    colon = re.compile(r"[^:{]*:(?!:)").match(code, shut + 1, body)
    if colon is not None:
        listed = entries(code, colon.end())
        if listed is None:
            return []
        members = {one[0] for one in listed[0]}
        found += [one.start() for one in alone.finditer(code, colon.end(), body) if one.start() not in members]
    for use in alone.finditer(code, body, ends):
        seen, _ended = in_sight(name, code, use.start())
        if seen is not None and paren < seen.at < shut:
            found.append(use.start())
    return found


#: The type's last word, with only space between it and the name.
_A_WORD_AHEAD = re.compile(r"(\w+|(?<=\S)>)\s+$")


def locals_apart(text: str, F, every: bool = False) -> str:
    """A local that hides a member for part of a method, under its own name.

        int sum(int n) { for (int width = 0; width < n; width++) n += width;
                         return n + width; }

    The last `width` is the member. Below, a name is one or the other for the
    whole of a method; so where a method has both, the local is renamed in the
    block it lasts for, by what each use of it refers to. With `every`, each
    such local is, and a parameter called as a member that is a reference is.
    """

    code = F._without_literals(text)
    shipped = F._classes_shipped()
    places: "dict[int, str]" = {}
    for owner in dict.fromkeys(name for name, *_rest in F._class_definitions(code)):
        if owner in shipped or owner.startswith("__"):
            continue
        names = None
        for paren, shut, body, ends in _bodies_of(code, owner, F):
            if every:
                for name in _references_of(code, owner, F):
                    places.update(dict.fromkeys(
                        _where_a_parameter_is(name, code, paren, shut, body, ends), name
                    ))
            words = set(re.findall(r"[A-Za-z_]\w*", code[body: ends]))
            if names is None:
                names = names_reached(code, owner, F)
            for name in sorted(words & names):
                if not any(
                    one.group(1) not in _NOT_DECLARING for one in re.compile(
                        rf"(\w+|>|[,\[])[\s*&]*(?<!\w){name}\b(?!\s*[.(]|\s*->)"
                    ).finditer(code, body, ends)
                ):
                    continue
                local: "list[int]" = []
                declared: "set[int]" = set()
                left: "list[int]" = []
                for use in re.compile(rf"(?<![\w.])(?<!->)(?<!::){name}\b(?!\s*::)").finditer(code, body, ends):
                    seen, _ended = in_sight(name, code, use.start())
                    if seen is None or not body < seen.at < ends:
                        if seen is None:
                            left.append(use.start())
                        continue
                    local.append(use.start())
                    # A capture filled where it is written is found by the
                    # comma or bracket ahead of its name.
                    said = re.compile(rf"[\s,\[&*]*{name}\b").match(code, seen.at)
                    declared.add(said.end() - len(name) if said else seen.at)
                left = [at for at in left if at not in declared]
                # One that is declared and never used again.
                unused = [
                    at for at in left
                    for before in [_A_WORD_AHEAD.search(code, max(body, at - 80), at)]
                    if before is not None and before.group(1) not in _NOT_DECLARING
                    and re.compile(rf"{name}\s*(?:[;:{{\[]|=(?!=))").match(code, at)
                ]
                if (local or unused) and (every or len(left) > len(unused)):
                    places.update(dict.fromkeys([*local, *declared, *unused], name))
    for at in sorted(places, reverse=True):
        ends = at + len(places[at])
        if code[at: ends] != places[at]:
            raise F.CppTranslationError(
                "<c++>", code.count("\n", 0, at) + 1,
                f"`{places[at]}` is a member and a local here, and where the "
                f"local is declared is not read; give one of them another name",
            )
        text = f"{text[:ends]}__in_block{text[ends:]}"
    return text


_NAMED_WITH_A_SCOPE = re.compile(
    r"(?<![\w>:.])(?:::\s*)?(?:[A-Za-z_]\w*\s*::\s*)*(?<=::)\s*([A-Za-z_]\w*)(?!\w|\s*(?:::|<)|\s+[A-Za-z_])"
    r"|(?<![\w>:.])::\s*([A-Za-z_]\w*)(?!\w|\s*(?:::|<)|\s+[A-Za-z_])"
)


def _function_around(code: str, at: int, F):
    """(class or None, its parameters' parenthesis, where they close, the
    body's braces) of the function `at` is in; None where it is in none."""

    from .cpp_plainer import _where_the_body_opens

    ended = None
    for region in regions(code, at):
        if isinstance(region, tuple):
            ended = region
    if ended is None or ended[0] != "function":
        return None
    paren = ended[1]
    shut = _closer_of(code, paren)
    body = _where_the_body_opens(code, shut + 1, F)
    if body < 0:
        return None
    owner = F._class_holding(code, paren)
    if owner is None:
        written = re.search(
            r"([A-Za-z_]\w*)\s*(?:<[^;{}()]*>\s*)?::\s*(?:~?[A-Za-z_]\w*|operator[^;{}()]*)\s*$",
            code[max(0, paren - 300): paren],
        )
        owner = written.group(1) if written else None
    return owner, paren, shut, body, _closer_of(code, body)


#: What a lambda takes with it, and where its body opens.
_A_LAMBDA = re.compile(
    r"(?<![\w\])\s])\s*\[([^\[\];{}]*)\]\s*(?=[({])|\breturn\s*\[([^\[\];{}]*)\]\s*(?=[({])"
)


def locals_of_lambdas_apart(text: str, F) -> str:
    """A local of a lambda's that hides what the lambda took with it.

        [x](int y) { { int x = 9; y += x; } return y + x; }

    Below, what is taken is a member of the lambda's own, and a name is one
    or the other for the whole of its body; so the local is renamed.
    """

    from .cpp_plainer import _where_the_body_opens

    code = F._without_literals(text)
    places: "dict[int, str]" = {}
    for one in _A_LAMBDA.finditer(code):
        took = one.group(1) if one.group(1) is not None else one.group(2)
        if not took.strip():
            continue
        body = one.end()
        if code[body] == "(":
            body = _where_the_body_opens(code, _closer_of(code, body) + 1, F)
            if body < 0 or ";" in code[_closer_of(code, one.end()): body]:
                continue
        ends = _closer_of(code, body)
        words = set(re.findall(r"[A-Za-z_]\w*", code[body: ends]))
        if not re.match(r"\s*(?:=|&\s*(?:,|$))", took):
            words &= set(re.findall(r"[A-Za-z_]\w*", took))
        for name in sorted(words - _NOT_DECLARING):
            if not re.compile(
                rf"(?:[\w>][\s*&]*(?<!\w)|\bauto\b[\s&]*\[[^\]]*(?<!\w)){name}\s*[=;:,({{\[\])]"
            ).search(code, body, ends):
                continue
            inner: "set[int]" = set()
            taken: "set[int]" = set()
            for use in re.compile(rf"(?<![\w.])(?<!->)(?<!::){name}\b(?!\s*::)").finditer(code, body, ends):
                seen, _ended = in_sight(name, code, use.start())
                if seen is None:
                    continue
                if body < seen.at < ends:
                    inner |= {seen.at, use.start()}
                elif seen.at < one.end():
                    taken.add(use.start())
            # Where a local is declared, the name still reads as the outer.
            if taken - inner:
                places.update(dict.fromkeys(inner, name))
    for at in sorted(places, reverse=True):
        ends = at + len(places[at])
        text = f"{text[:ends]}__in_lambda{text[ends:]}"
    return text


def _end_of_the_block(code: str, at: int) -> int:
    """Where the block that holds `at` ends."""

    depth = 0
    for one in _BRACKET.finditer(code, at):
        depth += 1 if one.group() in "([{" else -1
        if depth < 0:
            return one.start()
    return len(code)


def meant_from_outside(text: str, F) -> str:
    """`::count` where something nearer is called `count` as well.

        int count = 7;
        int f(int count) { ::count += count; return count; }

    The `::` is taken off below, and so is `red::` of a namespace, and what
    is left would mean the nearer one. So a local or a parameter that hides
    what is named so is given a name of its own; and where it is a member
    that does, the file's variable is.
    """

    code = F._without_literals(text)
    scopes = set(re.findall(r"\bnamespace\s+([A-Za-z_]\w*)", code)) - {"std"}
    places: "dict[int, tuple[str, str]]" = {}
    outside: "set[str]" = set()
    level = None
    for use in _NAMED_WITH_A_SCOPE.finditer(code):
        name = use.group(1) or use.group(2)
        ahead = re.findall(r"[A-Za-z_]\w*", use.group()[: -len(name)])
        if ahead and ahead[-1] not in scopes:
            continue
        at = use.end() - len(name)
        seen, _ended = in_sight(name, code, at)
        around = _function_around(code, at, F)
        if around is None:
            continue
        owner, paren, shut, body, ends = around
        if seen is not None and paren < seen.at < ends:
            alone = re.compile(rf"(?<![\w.])(?<!->)(?<!::){name}\b(?!\s*::)")
            if seen.at < shut:
                hiding = _where_a_parameter_is(name, code, paren, shut, body, ends)
            else:
                hiding = [seen.at]
                #: From a `using red::level;` on, a bare one is that.
                brought = [
                    (one.end(), _end_of_the_block(code, one.end()))
                    for one in re.compile(
                        rf"\busing\s+[\w\s:]*::\s*{name}\s*;"
                    ).finditer(code, body, ends)
                ]
                for one in alone.finditer(code, body, ends):
                    if any(
                        seen.at < begins < one.start() < shuts for begins, shuts in brought
                    ):
                        continue
                    other, _ended = in_sight(name, code, one.start())
                    if other is not None and other.at == seen.at:
                        hiding.append(one.start())
            hiding = [one for one in hiding if not re.search(r"::\s*$", code[max(0, one - 20): one])]
            if not hiding:
                raise F.CppTranslationError(
                    "<c++>", 0,
                    f"`{use.group().strip()}` is hidden by a `{name}` nearer to it, and "
                    f"py2bin cannot tell the two apart here; give one of them "
                    f"another name",
                )
            places.update(dict.fromkeys(hiding, (name, "__in_block")))
        elif not ahead and owner is not None and name in names_reached(code, owner, F):
            if level is None:
                level = file_level(code)
            if at_file_level(name, code, level, at) is not None:
                outside.add(name)
    for name in outside:
        if re.search(rf"^[ \t]*#[^\n]*\b{name}\b", code, re.M):
            raise F.CppTranslationError(
                "<c++>", 0,
                f"`::{name}` is the file's where a member is called {name} as "
                f"well, and a directive names it too; give one of them another name",
            )
        for one in re.finditer(rf"(?<![\w.])(?<!->){name}(?!\w|\s*::)", code):
            at = one.start()
            if at in places:
                continue
            qualified = re.search(r"([\w>]?)\s*::\s*$", code[max(0, at - 40): at])
            if qualified is not None and qualified.group(1):
                continue
            if qualified is None:
                seen, _ended = in_sight(name, code, at)
                owner = F._class_holding(code, at)
                around = _function_around(code, at, F)
                if seen is not None and around is not None:
                    continue
                if around is not None:
                    if around[1] < at < around[2] and re.match(r"\s*(?:[,)=\[])", code[at + len(name):]) and re.search(r"[\w>*&]\s*$", code[max(0, at - 20): at]):
                        continue
                    owner = around[0]
                if owner is not None and name in names_reached(code, owner, F):
                    continue
                if around is None and level[at: at + len(name)] != name:
                    continue
            places[at] = (name, "__of_the_file")
    for at in sorted(places, reverse=True):
        name, added = places[at]
        ends = at + len(name)
        text = f"{text[:ends]}{added}{text[ends:]}"
    return text
