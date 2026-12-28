"""What an integer constant expression is worth, by C++'s own rules.

A name means what is declared nearest around where it is written, and only a
constant has a value here: a parameter, a variable that may change, or
anything this cannot read settles nothing, and what asked is told so. Sums are
done in the type C++ does them in, so a division drops its fraction, an
unsigned number wraps, and a `bool` is no more than one.
"""

from __future__ import annotations

import bisect
import functools

from . import patterns as re

_BITS = {
    "bool": 1, "char": 8, "signed char": 8, "unsigned char": 8,
    "short": 16, "unsigned short": 16, "int": 32, "unsigned int": 32,
    "long long": 64, "unsigned long long": 64,
}
_RANK = {"int": 0, "unsigned int": 0, "long": 1, "unsigned long": 1,
         "long long": 2, "unsigned long long": 2}
_EXACT = {
    "int8_t": "signed char", "uint8_t": "unsigned char", "int16_t": "short",
    "uint16_t": "unsigned short", "int32_t": "int", "uint32_t": "unsigned int",
}
_WIDE = {"int64_t": 1, "ptrdiff_t": 1, "ssize_t": 1, "intptr_t": 1,
         "size_t": 0, "uint64_t": 0, "uintptr_t": 0}
_SPECIFIERS = frozenset(
    "static const constexpr inline extern volatile mutable register thread_local "
    "typename struct public private protected".split()
)
_NEVER_A_TYPE = frozenset(
    "return else case goto new delete throw using typedef sizeof namespace template "
    "class enum union if while for switch do operator default break continue "
    "co_return co_yield not and or".split()
)
_STEPS = 100_000


class _Unsettled(Exception):
    pass


def type_named(spelled: str, windows: bool) -> "str | None":
    """An integer type's one name, or None where it is not one."""

    words = [
        one for one in spelled.replace("std::", " ").split() if one not in _SPECIFIERS
    ]
    if len(words) == 1:
        word = words[0]
        if word in ("bool", "_Bool"):
            return "bool"
        if word in _EXACT:
            return _EXACT[word]
        if word in _WIDE:
            base = "long long" if windows else "long"
            return base if _WIDE[word] else "unsigned " + base
    if not words or not set(words) <= {"int", "char", "short", "long", "signed", "unsigned"}:
        return None
    unsigned = "unsigned" in words
    if "char" in words:
        return "unsigned char" if unsigned else "signed char" if "signed" in words else "char"
    if "short" in words:
        base = "short"
    else:
        base = ["int", "long", "long long"][min(words.count("long"), 2)]
    return "unsigned " + base if unsigned else base


def _bits(kind: str, windows: bool) -> int:
    if kind in ("long", "unsigned long"):
        return 32 if windows else 64
    return _BITS[kind]


def _signed(kind: str) -> bool:
    return kind != "bool" and not kind.startswith("unsigned")


def converted(value: int, kind: str, windows: bool) -> int:
    if kind == "bool":
        return int(value != 0)
    bits = _bits(kind, windows)
    value &= (1 << bits) - 1
    return value - (1 << bits) if _signed(kind) and value >> (bits - 1) else value


# ---- where a name is declared -----------------------------------------------


class _Blocks:
    """The braces of a text, each with the one it stands in."""

    def __init__(self, bare: str) -> None:
        self.bare = bare
        self.opens: "list[int]" = []
        self.shuts: "list[int]" = []
        self.around: "list[int]" = []
        held: "list[int]" = []
        for found in re.finditer(r"[{}]", bare):
            if found.group() == "{":
                self.around.append(held[-1] if held else -1)
                held.append(len(self.opens))
                self.opens.append(found.start())
                self.shuts.append(len(bare))
            elif held:
                self.shuts[held.pop()] = found.start()

    def holding(self, at: int) -> int:
        which = bisect.bisect_left(self.opens, at) - 1
        while which >= 0 and self.shuts[which] < at:
            which = self.around[which]
        return which

    @functools.lru_cache(maxsize=None)
    def head(self, which: int) -> str:
        """What stands in front of a block, back to the statement before it."""

        opening = self.opens[which]
        return self.bare[_statement_starts(self, opening): opening]

    def kind(self, which: int) -> str:
        if which < 0:
            return "file"
        head = self.head(which)
        found = re.search(r"(?<![\w.<,])(?:typedef\s+)?(class|struct|union|enum|namespace)\b[^()=]*$", head)
        if found is None:
            return "extern" if re.search(r"\bextern\s*$", head) else "block"
        if found.group(1) == "enum":
            return "scoped enum" if re.search(r"\benum\s+(?:class|struct)\b", head) else "enum"
        return "file" if found.group(1) == "namespace" else "class"


def _statement_starts(blocks: _Blocks, at: int) -> int:
    """Where the statement, or the parenthesised list, `at` stands in begins."""

    bare = blocks.bare
    index, depth = at - 1, 0
    while index >= 0:
        letter = bare[index]
        if letter in ")]":
            depth += 1
        elif letter in "([":
            if depth == 0:
                return index + 1
            depth -= 1
        elif letter == "}":
            which = bisect.bisect_right(blocks.opens, index) - 1
            while which >= 0 and blocks.shuts[which] != index:
                which -= 1
            if which < 0:
                return index + 1
            before = bare[: blocks.opens[which]].rstrip()
            if depth == 0 and not re.search(r"(?:[=,(<>\[]|\breturn)$", before[-8:]):
                word = re.search(r"([A-Za-z_]\w*)$", before[-80:])
                start = max(before.rfind(one) for one in ";{}")
                if word is None or word.group(1) in ("else", "do", "try", "const", "override", "noexcept") or (
                    re.search(r"\b(?:class|struct|union|enum|namespace)\b", before[start + 1:])
                ):
                    return index + 1
            index = blocks.opens[which]
        elif letter in ";{" and depth == 0:
            return index + 1
        index -= 1
    return 0


@functools.lru_cache(maxsize=6)
def _blocks_of(bare: str) -> _Blocks:
    return _Blocks(bare)


def _pieces_of(text: str) -> "list[str]":
    """Split at the commas nothing encloses."""

    out, depth, last = [], 0, 0
    for index, letter in enumerate(text):
        if letter in "([{<":
            depth += 1
        elif letter in ")]}>":
            depth -= 1
        elif letter == "," and depth == 0:
            out.append(text[last:index])
            last = index + 1
    out.append(text[last:])
    return out


_DECLARES = re.compile(
    r"\s*(?:(?:public|private|protected|default|case\s+[^:;]*|[A-Za-z_]\w*)\s*:(?!:)\s*)*"
    # Each word whole, or one could be read as many in as many ways.
    r"((?:[A-Za-z_][\w:]*(?![\w:])(?:\s*<[^;{}()]*>(?:::[\w:]+)?)?\s*)+)([*&\s]*)$"
)


def _declared_as(prefix: str, listed: bool) -> "tuple[str, str] | None":
    """The type, and the stars, that `prefix` gives the name after it."""

    pieces = _pieces_of(prefix)
    last = pieces[-1]
    found = _DECLARES.match(last)
    if found is not None:
        words = re.findall(r"[A-Za-z_]\w*", found.group(1))
        if words and words[0] not in _NEVER_A_TYPE and not set(words) <= _SPECIFIERS - {"const", "constexpr"}:
            return found.group(1), found.group(2)
        return None
    if listed and len(pieces) > 1 and re.fullmatch(r"[*&\s]*", last):
        first = re.match(
            r"(.*?[\w>*&\s])(?<!\w)[A-Za-z_]\w*\s*(?:=(?!=).*|\[.*|\(.*|\{.*)?$", pieces[0], re.S
        )
        if first is not None:
            held = _DECLARES.match(first.group(1))
            if held is not None:
                words = re.findall(r"[A-Za-z_]\w*", held.group(1))
                if words and words[0] not in _NEVER_A_TYPE:
                    return held.group(1), last
    return None


class Declared:
    """What a name is: where, and what it is worth if it is a constant."""

    def __init__(self, at: int, kind: "str | None" = None, value: "tuple[int, int] | None" = None,
                 counts: "tuple[int, int] | None" = None, function: bool = False) -> None:
        self.at, self.kind, self.value = at, kind, value
        #: An enumerator with no value of its own: how far past which one.
        self.counts, self.function = counts, function


class Reader:
    """Reads constants out of one text."""

    def __init__(self, text: str, F) -> None:
        self.text, self.F = text, F
        self.bare = F._without_literals(text)
        self.blocks = _blocks_of(self.bare)
        self.windows = F._UNIT_TARGET.startswith("windows")
        self.steps = 0
        self.asking: "set[int]" = set()

    # -- finding

    def declared(self, name: str, at: int) -> "Declared | None":
        spots = [one.start() for one in re.finditer(rf"(?<![\w.]){re.escape(name)}(?!\w)", self.bare)]
        which = self.blocks.holding(at)
        while True:
            kind = self.blocks.kind(which)
            found = self._in(name, spots, which, at, kind in ("file", "class", "extern"))
            if found is not None:
                return found
            if kind == "class":
                found = self._in_bases(name, spots, which, set())
            elif kind == "block":
                owner = re.search(r"([A-Za-z_]\w*)\s*::\s*~?\w+\s*\(", self.blocks.head(which))
                if owner is not None:
                    found = self._in_class(name, spots, owner.group(1), set())
            if found is not None:
                return found
            if which < 0:
                return None
            which = self.blocks.around[which]

    def _in_class(self, name: str, spots: "list[int]", owner: str, seen: "set[int]") -> "Declared | None":
        for head in re.finditer(
            rf"(?<![\w.<,])(?:class|struct|union)\s+{re.escape(owner)}\b[^;{{}}()]*\{{", self.bare
        ):
            which = bisect.bisect_left(self.blocks.opens, head.end() - 1)
            if which in seen:
                return None
            seen.add(which)
            return self._in(name, spots, which, len(self.bare), True) or self._in_bases(
                name, spots, which, seen
            )
        return None

    def _in_bases(self, name: str, spots: "list[int]", which: int, seen: "set[int]") -> "Declared | None":
        listed = re.search(r"(?<!:):(?!:)(.*)$", self.blocks.head(which), re.S)
        for one in _pieces_of(listed.group(1)) if listed is not None else ():
            words = [
                word for word in re.findall(r"[A-Za-z_]\w*", one.split("<")[0])
                if word not in ("public", "private", "protected", "virtual")
            ]
            found = self._in_class(name, spots, words[-1], seen) if words else None
            if found is not None:
                return found
        return None

    def _in(self, name: str, spots: "list[int]", which: int, at: int, anywhere: bool) -> "Declared | None":
        low = self.blocks.opens[which] if which >= 0 else -1
        high = self.blocks.shuts[which] if which >= 0 else len(self.bare)
        before = [one for one in spots if low < one < min(at, high)]
        for spot in reversed(before):
            found = self._declaration_at(name, spot, which, at)
            if found is not None:
                return found
        if anywhere:
            for spot in spots:
                if at <= spot < high and spot > low:
                    found = self._declaration_at(name, spot, which, at)
                    if found is not None:
                        return found
        return None

    def _declaration_at(self, name: str, spot: int, which: int, at: int) -> "Declared | None":
        bare = self.bare
        inside = self.blocks.holding(spot)
        after = spot + len(name)
        while after < len(bare) and bare[after] in " \t\r\n":
            after += 1
        if inside != which:
            level = inside
            if level < 0 or self.blocks.around[level] != which:
                # A namespace's names are found where it is the file's.
                while level >= 0 and level != which and self.blocks.kind(level) in ("file", "extern"):
                    level = self.blocks.around[level]
                if level != which:
                    return None
            elif self.blocks.kind(inside) == "enum":
                return self._enumerator(spot, after, inside)
            elif self.blocks.kind(inside) not in ("file", "extern"):
                return None
        start = _statement_starts(self.blocks, spot)
        opener = bare[start - 1] if start else ""
        prefix = bare[start:spot]
        if opener == "[" and start:
            shut = self._closes(start - 1)
            ahead = bare[max(0, start - 40): start - 1]
            if re.search(r"\bauto\s*&{0,2}\s*$", ahead):
                return Declared(spot)
            if bare[after:after + 1] == "=" and at <= self.F._end_of_statement(bare, shut + 1):
                return Declared(spot)
            return None
        opened = re.search(r"\btemplate\s*<", prefix)
        if opened is not None and prefix.count("<") > prefix.count(">"):
            shut = bare.find(">", spot)
            return Declared(spot) if at <= self.F._end_of_statement(bare, shut + 1) else None
        in_a_list = opener == "("
        head = re.search(r"([A-Za-z_]\w*)\s*$", bare[max(0, start - 60): start - 1]) if in_a_list else None
        listed = not in_a_list or head is not None and head.group(1) == "for"
        spelled = _declared_as(prefix, listed)
        if spelled is None:
            # The rest of a `for`'s head stands after its first `;`.
            return None
        if in_a_list or self._in_a_for(start):
            opening = start - 1 if in_a_list else self._in_a_for(start) - 1
            shut = self._closes(opening)
            if shut < 0:
                return None
            if in_a_list and not listed and (head is None or head.group(1) != "catch"):
                ahead = bare[shut + 1: shut + 200]
                if head is not None and head.group(1) in ("if", "while", "switch"):
                    # `if (int n = f())`, and not `if (x * n)`.
                    if bare[after:after + 1] != "=" or bare[after:after + 2] == "==":
                        return None
                elif re.match(r"\s*:(?!:)", ahead):
                    # What a constructor gives its members, and then its body.
                    from .cpp_plainer import _where_the_body_opens

                    body = _where_the_body_opens(bare, shut + 1, self.F)
                    return Declared(spot) if 0 <= body and at < self.F._matching(bare, body) else None
                elif not re.match(
                    r"\s*(?:(?:const|volatile|noexcept|override|final|mutable|try)\b\s*|noexcept\s*\([^()]*\)\s*|&{1,2}\s*)*"
                    r"(?:->[^;{}()]*)?\{", ahead,
                ):
                    # `f(x * n)`, which multiplies - or a prototype, whose
                    # names are nowhere else.
                    return Declared(spot) if at <= shut and re.match(
                        r"\s*(?:(?:const|noexcept|override|final)\s*)*(?:=\s*\w+\s*)?;", ahead
                    ) and re.search(r"[\w>*&]\s*[\s*&~][A-Za-z_]\w*\s*$", bare[
                        _statement_starts(self.blocks, opening): opening
                    ]) and "=" not in bare[_statement_starts(self.blocks, opening): opening] else None
            if at > self.F._end_of_statement(bare, shut + 1):
                return None
            return Declared(spot)
        kind, stars = spelled
        words = set(re.findall(r"[A-Za-z_]\w*", kind))
        follows = bare[after:after + 1]
        if follows == "(":
            shut = self._closes(after)
            given = bare[after + 1: shut]
            if not given.strip() or shut < 0 or re.search(r"[A-Za-z_]\w*\s*[*&\s]\s*\w*\s*(?:,|$)", given):
                return Declared(spot, function=True)
            value = (after + 1, shut)
        elif follows == "{":
            value = (after + 1, self.F._matching(bare, after) - 1)
        elif follows == "=" and bare[after:after + 2] != "==":
            value = (after + 1, self._ends(after + 1))
        elif follows in ";,:[":
            return Declared(spot) if follows != ":" or bare[after:after + 2] != "::" else None
        else:
            return None
        if stars.strip() or not words & {"const", "constexpr"} or "volatile" in words:
            return Declared(spot)
        plain = " ".join(one for one in re.sub(r"\bstd\s*::", " ", kind).split() if one not in _SPECIFIERS)
        named = "auto" if plain == "auto" else type_named(plain, self.windows)
        return Declared(spot, named, value if named else None)

    def _in_a_for(self, start: int) -> int:
        """Past the `(` of the `for` whose head `start` is inside of, or 0."""

        if not start or self.bare[start - 1] != ";":
            return 0
        opened = _statement_starts(self.blocks, start - 1)
        if opened and self.bare[opened - 1] == "(":
            return opened
        return 0

    def _closes(self, opening: int) -> int:
        depth = 0
        for index in range(opening, len(self.bare)):
            letter = self.bare[index]
            if letter in "([":
                depth += 1
            elif letter in ")]":
                depth -= 1
                if depth == 0:
                    return index
        return -1

    def _ends(self, at: int) -> int:
        depth = 0
        for index in range(at, len(self.bare)):
            letter = self.bare[index]
            if letter in "([{":
                depth += 1
            elif letter in ")]}":
                depth -= 1
                if depth < 0:
                    return index
            elif letter in ";," and depth == 0:
                # `is_same<int, int>::value` has a comma of its own.
                if letter == "," and re.search(r"\w\s*<[^<>;(){}]*$", self.bare[at:index]) and re.match(
                    r"[^;(){}]*?>\s*(?:::|\(|\{)", self.bare[index:]
                ):
                    continue
                return index
        return len(self.bare)

    def _enumerator(self, spot: int, after: int, which: int) -> "Declared | None":
        opening = self.blocks.opens[which] + 1
        before = _pieces_of(self.bare[opening:spot])
        if before[-1].strip():
            return None
        if self.bare[after:after + 1] == "=":
            return Declared(spot, "int", (after + 1, self._ends(after + 1)))
        if self.bare[after:after + 1] not in (",", "}"):
            return None
        at = opening + len(",".join(before[:-1]))
        for back, piece in enumerate(reversed(before[:-1]), 1):
            at -= len(piece)
            if "=" in piece:
                equals = at + piece.index("=") + 1
                return Declared(spot, "int", (equals, at + len(piece)), counts=(back, 0))
            at -= 1
        return Declared(spot, "int", counts=(len(before) - 1, 1))

    # -- working out

    def worth(self, found: "Declared") -> "tuple[int, str]":
        if found.kind is None or found.at in self.asking:
            raise _Unsettled
        past, from_zero = found.counts or (0, 0)
        if from_zero:
            return past, "int"
        if found.value is None:
            raise _Unsettled
        self.asking.add(found.at)
        try:
            start, end = found.value
            value, kind = self.value_of(self.text[start:end], found.at, {})
        finally:
            self.asking.discard(found.at)
        if found.counts:
            return value + past, "int"
        if found.kind == "auto":
            return value, kind
        if found.kind == "int" and not -(1 << 31) <= value < 1 << 31 and self.blocks.kind(
            self.blocks.holding(found.at)
        ) == "enum":
            return value, kind
        return converted(value, found.kind, self.windows), found.kind

    def value_of(self, spelled: str, at: "int | None", given: "dict", functions=None,
                 depth: int = 0) -> "tuple[int, str]":
        tree = _parsed(self.sized(spelled))
        return _Worker(self, at, given, functions or {}, depth).of(tree)


    def sized(self, spelled: str) -> str:
        """`sizeof(int)` as the number it is, where that is known here."""

        def one(match: "re.Match[str]") -> str:
            named = " ".join(re.sub(r"\b(?:const|volatile)\b", " ", match.group(1)).split())
            if named.endswith("*"):
                return "8uz"
            size = self.F._SIZE_OF.get(named)
            if size is None and named in ("long", "unsigned long", "long int", "unsigned long int"):
                size = 4 if self.windows else 8
            if size is None and named in ("size_t", "ptrdiff_t", "int64_t", "uint64_t"):
                size = 8
            if size is None:
                raise _Unsettled
            return f"{size}uz"

        return re.sub(r"\bsizeof\s*\(([^()]*)\)", one, spelled)


# ---- expressions ------------------------------------------------------------

_TOKEN = re.compile(
    r"\s*(?:(0[xX][0-9a-fA-F']+|0[bB][01']+|\d[\d']*)([uUlLzZ]*)(?![\w.])"
    r"|('(?:[^'\\]|\\.[0-7a-fA-F]*)')"
    r"|([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)"
    r"|(<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%<>&|^!~?:(),]))"
)
_LEVELS = [["||"], ["&&"], ["|"], ["^"], ["&"], ["==", "!="], ["<", ">", "<=", ">="],
           ["<<", ">>"], ["+", "-"], ["*", "/", "%"]]
_WORDS = {"and": "&&", "or": "||", "not": "!"}
_SIMPLE = {"n": 10, "t": 9, "r": 13, "0": 0, "a": 7, "b": 8, "f": 12, "v": 11,
           "\\": 92, "'": 39, '"': 34}
_A_TYPE = frozenset("int char short long signed unsigned bool _Bool const".split()) | set(_EXACT) | set(_WIDE)


@functools.lru_cache(maxsize=4000)
def _parsed_or_none(spelled: str):
    try:
        return _Parser(spelled).whole()
    except (_Unsettled, IndexError, RecursionError):
        return None


def _parsed(spelled: str):
    tree = _parsed_or_none(spelled.strip())
    if tree is None:
        raise _Unsettled
    return tree


class _Parser:
    def __init__(self, spelled: str) -> None:
        self.tokens: "list[tuple]" = []
        at = 0
        spelled = spelled.rstrip()
        while at < len(spelled):
            found = _TOKEN.match(spelled, at)
            if found is None:
                raise _Unsettled
            number, suffix, letter, name, sign = found.groups()
            if number is not None:
                self.tokens.append(("number", number.replace("'", ""), suffix.lower()))
            elif letter is not None:
                self.tokens.append(("letter", letter[1:-1]))
            elif name is not None:
                name = re.sub(r"\s+", "", name)
                name = name[5:] if name.startswith("std::") else name
                self.tokens.append(("sign", _WORDS[name]) if name in _WORDS else ("name", name))
            else:
                self.tokens.append(("sign", sign))
            at = found.end()
        self.tokens.append(("end", ""))
        self.at = 0

    def sign(self, *ones: str) -> "str | None":
        kind, value = self.tokens[self.at][:2]
        return value if kind == "sign" and value in ones else None

    def take(self, one: str) -> None:
        if self.sign(one) is None:
            raise _Unsettled
        self.at += 1

    def whole(self):
        tree = self.chosen()
        if self.tokens[self.at][0] != "end":
            raise _Unsettled
        return tree

    def chosen(self):
        asked = self.level(0)
        if self.sign("?") is None:
            return asked
        self.at += 1
        first = self.chosen()
        self.take(":")
        return ("?", asked, first, self.chosen())

    def level(self, which: int):
        if which == len(_LEVELS):
            return self.unary()
        left = self.level(which + 1)
        while (sign := self.sign(*_LEVELS[which])) is not None:
            self.at += 1
            left = (sign, left, self.level(which + 1))
        return left

    def a_type(self) -> "str | None":
        words, at = [], self.at
        while self.tokens[at][0] == "name" and self.tokens[at][1] in _A_TYPE:
            words.append(self.tokens[at][1])
            at += 1
        if not words:
            return None
        self.at = at
        return " ".join(words)

    def unary(self):
        sign = self.sign("-", "+", "!", "~")
        if sign is not None:
            self.at += 1
            return ("unary " + sign, self.unary())
        if self.sign("(") is not None:
            back = self.at
            self.at += 1
            kind = self.a_type()
            if kind is not None and self.sign(")") is not None:
                self.at += 1
                return ("cast", kind, self.unary())
            self.at = back + 1
            inside = self.chosen()
            self.take(")")
            return inside
        token = self.tokens[self.at]
        if token[0] == "number":
            self.at += 1
            return ("number", token[1], token[2])
        if token[0] == "letter":
            self.at += 1
            letter = token[1]
            if len(letter) == 1 and ord(letter) < 128:
                return ("letter", ord(letter))
            if len(letter) == 2 and letter[1] in _SIMPLE:
                return ("letter", _SIMPLE[letter[1]])
            raise _Unsettled
        if token[0] != "name":
            raise _Unsettled
        if token[1] == "static_cast":
            self.at += 1
            self.take("<")
            kind = self.a_type()
            if kind is None:
                raise _Unsettled
            self.take(">")
            self.take("(")
            inside = self.chosen()
            self.take(")")
            return ("cast", kind, inside)
        kind = self.a_type()
        if kind is not None:
            self.take("(")
            inside = self.chosen()
            self.take(")")
            return ("cast", kind, inside)
        self.at += 1
        if token[1] in ("true", "false"):
            return ("truth", token[1] == "true")
        if self.sign("(") is None:
            return ("name", token[1])
        self.at += 1
        given = []
        while self.sign(")") is None:
            given.append(self.chosen())
            if self.sign(",") is None:
                break
            self.at += 1
        self.take(")")
        return ("call", token[1], given)


class _Worker:
    def __init__(self, reader: Reader, at: "int | None", given: "dict", functions: "dict",
                 depth: int) -> None:
        self.reader, self.at, self.given = reader, at, given
        self.functions, self.depth = functions, depth
        self.windows = reader.windows

    def of(self, tree) -> "tuple[int, str]":
        self.reader.steps += 1
        if self.reader.steps > _STEPS:
            raise _Unsettled
        what = tree[0]
        if what == "number":
            return self.number(tree[1], tree[2])
        if what == "letter":
            return tree[1], "char"
        if what == "truth":
            return int(tree[1]), "bool"
        if what == "cast":
            kind = type_named(tree[1], self.windows)
            if kind is None:
                raise _Unsettled
            return converted(self.of(tree[2])[0], kind, self.windows), kind
        if what == "name":
            return self.name(tree[1])
        if what == "call":
            return self.call(tree[1], tree[2])
        if what == "?":
            # One arm is worked out and the other is only asked its type: a
            # function that calls itself ends in the arm that is taken.
            asked = self.of(tree[1])[0]
            value, kind = self.of(tree[2] if asked else tree[3])
            other = self.kind_of(tree[3] if asked else tree[2])
            if other is not None and other != kind:
                kind = self.common(kind, other)
            return converted(value, kind, self.windows), kind
        if what == "&&":
            return int(bool(self.of(tree[1])[0]) and bool(self.of(tree[2])[0])), "bool"
        if what == "||":
            return int(bool(self.of(tree[1])[0]) or bool(self.of(tree[2])[0])), "bool"
        if what == "unary !":
            return int(not self.of(tree[1])[0]), "bool"
        if what.startswith("unary"):
            value, kind = self.of(tree[1])
            kind = self.promoted(kind)
            made = {"-": -value, "+": value, "~": ~value}[what[-1]]
            return self.fits(made, kind), kind
        left, one = self.of(tree[1])
        right, two = self.of(tree[2])
        if what in ("<<", ">>"):
            kind = self.promoted(one)
            if not 0 <= right < _bits(kind, self.windows):
                raise _Unsettled
            if what == ">>":
                return left >> right, kind
            return converted(left << right, kind, self.windows), kind
        kind = self.common(one, two)
        left, right = (converted(value, kind, self.windows) for value in (left, right))
        if what in ("==", "!=", "<", ">", "<=", ">="):
            return int({
                "==": left == right, "!=": left != right, "<": left < right,
                ">": left > right, "<=": left <= right, ">=": left >= right,
            }[what]), "bool"
        if what in "/%":
            if right == 0:
                raise _Unsettled
            whole = abs(left) // abs(right)
            whole = -whole if (left < 0) != (right < 0) else whole
            made = whole if what == "/" else left - whole * right
        else:
            made = {
                "+": left + right, "-": left - right, "*": left * right,
                "&": left & right, "|": left | right, "^": left ^ right,
            }[what]
        return self.fits(made, kind), kind

    def kind_of(self, tree) -> "str | None":
        """The type of an arm that is not taken, or None where it is not said."""

        what = tree[0]
        if what == "call":
            function = self.functions.get(tree[1])
            return None if function is None or function.answers == "auto" else function.answers
        if what == "cast":
            return type_named(tree[1], self.windows)
        if what in ("&&", "||", "==", "!=", "<", ">", "<=", ">=", "unary !"):
            return "bool"
        if what == "?":
            kinds = self.kind_of(tree[2]), self.kind_of(tree[3])
        elif what in ("number", "letter", "truth", "name"):
            try:
                return self.of(tree)[1]
            except _Unsettled:
                return None
        elif what.startswith("unary") or what in ("<<", ">>"):
            held = self.kind_of(tree[1])
            return None if held is None else self.promoted(held)
        else:
            kinds = self.kind_of(tree[1]), self.kind_of(tree[2])
        if None in kinds:
            return None
        return kinds[0] if kinds[0] == kinds[1] and what == "?" else self.common(*kinds)

    def fits(self, value: int, kind: str) -> int:
        held = converted(value, kind, self.windows)
        if held != value and _signed(kind):
            raise _Unsettled
        return held

    def number(self, spelled: str, suffix: str) -> "tuple[int, str]":
        small = spelled.lower()
        ten = not (small.startswith("0") and len(small) > 1)
        if small.startswith(("0x", "0b")):
            value = int(small, 0)
        elif ten:
            value = int(small)
        else:
            value = int(small, 8) if set(small) <= set("01234567") else 0
        longs = 2 if "ll" in suffix else 1 if "l" in suffix else 0
        if "z" in suffix:
            longs = 2 if self.windows else 1
        for base in ("int", "long", "long long")[longs:]:
            for kind in (
                ("unsigned " + base,) if "u" in suffix
                else (base,) if ten else (base, "unsigned " + base)
            ):
                if converted(value, kind, self.windows) == value:
                    return value, kind
        raise _Unsettled

    def promoted(self, kind: str) -> str:
        return kind if kind in _RANK else "int"

    def common(self, one: str, two: str) -> str:
        one, two = self.promoted(one), self.promoted(two)
        if one == two:
            return one
        if _RANK[one] < _RANK[two]:
            one, two = two, one
        if not _signed(one) or _signed(two):
            return one if _RANK[one] > _RANK[two] or not _signed(one) else two
        if _bits(one, self.windows) > _bits(two, self.windows):
            return one
        return "unsigned " + one

    def name(self, name: str) -> "tuple[int, str]":
        if name in self.given:
            return self.given[name]
        reader = self.reader
        if "::" in name:
            owner, _, member = name.rpartition("::")
            if "::" in owner:
                raise _Unsettled
            spots = [
                one.start() for one in
                re.finditer(rf"(?<![\w.]){re.escape(member)}(?!\w)", reader.bare)
            ]
            found = reader._in_class(member, spots, owner, set())
        elif self.at is None:
            return self.agreed(name)
        else:
            found = reader.declared(name, self.at)
        if found is None:
            raise _Unsettled
        return reader.worth(found)

    def agreed(self, name: str) -> "tuple[int, str]":
        """A name asked about with nothing said of where: every constant of it
        has to be worth the same."""

        reader = self.reader
        worth: "set[tuple[int, str]]" = set()
        for one in re.finditer(rf"(?<![\w.]){re.escape(name)}(?!\w)\s*[={{(,}}]", reader.bare):
            inside = reader.blocks.holding(one.start())
            if reader.blocks.kind(inside) == "enum":
                inside = reader.blocks.around[inside]
            found = reader._declaration_at(name, one.start(), inside, one.end())
            if found is not None and found.kind is not None:
                worth.add(reader.worth(found))
        if len(worth) != 1:
            raise _Unsettled
        return worth.pop()

    def call(self, name: str, given: list) -> "tuple[int, str]":
        function = self.functions.get(name)
        if function is None or len(function.names) != len(given) or self.depth >= 64:
            raise _Unsettled
        if name in self.given:
            raise _Unsettled
        if self.at is not None:
            local = self.reader.declared(name, self.at)
            if local is not None and not local.function:
                raise _Unsettled
        handed = {}
        for named, kind, one in zip(function.names, function.kinds, given):
            value, own = self.of(one)
            handed[named] = (converted(value, kind, self.windows), kind)
        value, own = self.reader.value_of(
            function.body, function.at, handed, self.functions, self.depth + 1
        )
        kind = own if function.answers == "auto" else function.answers
        return converted(value, kind, self.windows), kind


class Function:
    """A `constexpr` function written as one `return`."""

    def __init__(self, names, kinds, answers, body, at) -> None:
        self.names, self.kinds, self.answers = names, kinds, answers
        self.body, self.at = body, at


def functions_of(text: str, F) -> "dict[str, Function]":
    """The functions that can be answered while translating, by name.

    A name that means two things in the unit - overloads, a method called as
    a function is - is none of them.
    """

    bare = F._without_literals(text)
    windows = F._UNIT_TARGET.startswith("windows")
    out: "dict[str, Function]" = {}
    twice: "set[str]" = set()
    for found in F._CONSTEXPR_FUNCTION.finditer(bare):
        name = found.group(1)
        if name in out:
            twice.add(name)
        head = bare[found.start(): found.start(1)]
        answers = " ".join(one for one in head.split() if one not in _SPECIFIERS)
        answers = "auto" if answers == "auto" else type_named(answers, windows)
        names, kinds = [], []
        for part in F._split_arguments(found.group(2)):
            if not part.strip() or part.strip() == "void":
                continue
            plain = re.sub(r"\bconst\b|&", " ", part)
            spelled = re.fullmatch(r"\s*(.*?)\s*\b([A-Za-z_]\w*)\s*", plain, re.S)
            kinds.append(type_named(spelled.group(1), windows) if spelled else None)
            names.append(spelled.group(2) if spelled else "")
        if answers is None or None in kinds:
            twice.add(name)
        out[name] = Function(
            names, kinds, answers, text[found.start(3): found.end(3)].strip(), found.start(3)
        )
    for name in out:
        many = 0
        for one in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*\(", bare):
            shut = F._closing_paren(bare, one.end() - 1)
            if shut >= 0 and F._is_a_definition(bare, shut) and re.search(
                r"[\w>*&:]\s*$", bare[: one.start()][-4:]
            ):
                many += 1
        if many > 1:
            twice.add(name)
    return {name: one for name, one in out.items() if name not in twice}


@functools.lru_cache(maxsize=4)
def _reader_kept(text: str, target: str, F) -> Reader:
    return Reader(text, F)


def settled(spelled: str, text: str, F, at: "int | None" = None, functions=None
            ) -> "tuple[int, str] | None":
    """What `spelled`, written at `at`, is worth and its type - or None."""

    if not spelled.strip():
        return None
    reader = _reader_kept(text, F._UNIT_TARGET, F)
    reader.steps = 0
    reader.asking.clear()
    try:
        return reader.value_of(spelled, at, {}, functions)
    except (_Unsettled, RecursionError):
        return None


def as_written(value: int, kind: str = "int") -> str:
    """A literal worth `value` that is of the type `kind`."""

    if kind == "int":
        return str(value) if value >= 0 else f"({value})" if value > -(1 << 31) else "(-2147483647-1)"
    if kind == "bool":
        return f"((bool){value})"
    return f"(({kind}){literal(value)})"


def literal(value: int) -> str:
    """`value` as digits C reads as that number, whatever its size."""

    if value >= 1 << 63:
        return f"{value}ull"
    if value == -(1 << 63):
        return "(-9223372036854775807-1)"
    return str(value)


def given_to_templates(text: str, F) -> str:
    """`array<int, N>` as `array<int, 3>`, where the `N` in sight there is 3."""

    bare = F._without_literals(text)
    names = {found.group(1) for found in F._CONSTEXPR_INTEGER.finditer(bare)}
    if not names:
        return text
    reader = _reader_kept(text, F._UNIT_TARGET, F)
    edits: "list[tuple[int, int, str]]" = []
    for found in re.finditer(
        rf"(?<![\w.>:])({'|'.join(map(re.escape, sorted(names, key=len, reverse=True)))})(?=\s*[,>])", bare
    ):
        opening = _opens_angles(bare, found.start())
        if opening < 0 or F._closing_angle(bare, opening) < 0:
            continue
        named = re.search(r"([A-Za-z_]\w*)\s*$", bare[max(0, opening - 100): opening])
        if named is None or named.group(1) in ("template", "operator"):
            continue
        used = reader.declared(named.group(1), opening)
        if used is not None and not used.function and used.at != opening:
            whole = bare[max(0, used.at - 200): used.at]
            if not re.search(r"\b(?:class|struct|union|using)\s+$", whole):
                continue
        reader.steps = 0
        reader.asking.clear()
        try:
            declared = reader.declared(found.group(1), found.start())
            if declared is None:
                continue
            value, _kind = reader.worth(declared)
        except (_Unsettled, RecursionError):
            continue
        edits.append((found.start(), found.end(), str(value)))
    for start, end, written in reversed(edits):
        text = text[:start] + written + text[end:]
    return text


def _opens_angles(bare: str, at: int) -> int:
    """The `<` of the template arguments `at` is one of, or -1."""

    depth = 0
    for index in range(at - 1, max(-1, at - 2000), -1):
        letter = bare[index]
        if letter in ")]>":
            if letter == ">" and bare[index - 1] == "-":
                return -1
            depth += 1
        elif letter in "([<":
            if depth == 0:
                return index if letter == "<" else -1
            depth -= 1
        elif letter in ";{}":
            return -1
    return -1


def said_of_the_class(code: str, name: str, spelled: str, F, called: bool = False) -> str:
    """`code`, a class's body or a method of it, with the class's `name` as
    `spelled` - and a parameter or a local of that name left as it is."""

    bare = F._without_literals(code)
    found = list(re.finditer(
        rf"(\bthis\s*->\s*)?(?<!\w)(?<!::)(?<!\.)(?(1)|(?<!->)){re.escape(name)}\b(?!\s*(?:::{'' if called else '|' + chr(92) + '('}))",
        bare,
    ))
    if not found:
        return code
    reader = Reader(bare, F)
    out, last = [], 0
    for one in found:
        at = one.end() - len(name)
        if one.group(1) is None:
            around = reader.blocks.holding(at)
            if reader._declaration_at(name, at, around, at) is not None or (
                reader.declared(name, at) is not None
            ):
                continue
        out += [code[last: one.start()], spelled]
        last = one.end()
    return "".join([*out, code[last:]])
