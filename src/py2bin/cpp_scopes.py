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
                return [], last - len(word) + 1, None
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
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", code[region.start + one.end(): shut]):
            return Seen("auto", at=region.start + one.end())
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
