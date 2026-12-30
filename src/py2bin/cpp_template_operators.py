"""An operator of a class that is a template: `template <class T> Log &operator<<(const T &v)`.

It is written as a member template with a name, and what uses it as a call:

    log << 1 << text;    log.__py2bin_each_shl(1).__py2bin_each_shl(text);
    a = 5;               a.__py2bin_each_assign(5);

after which the copies of it are made as those of any member template are.
Where the class has an operator written for just what is given, that is the
one C++ calls, and what is written stays.
"""

import re

PREFIX = "__py2bin_each_"

_LEVELS = (
    ("*", "/", "%"), ("+", "-"), ("<<", ">>"), ("<", ">", "<=", ">="), ("==", "!="),
    ("&",), ("^",), ("|",), ("&&",), ("||",), ("?", ":"),
    ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="),
)
_LEVEL = {one: len(_LEVELS) - at for at, row in enumerate(_LEVELS) for one in row}
_GIVES = _LEVEL["="]

_TOKEN = re.compile(
    r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*(?s:.*?)\*/'
    r"|[A-Za-z_]\w*|\.?\d(?:[eEpP][+-]|[\w.])*"
    r"|<<=|>>=|->\*|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|::|\S"
)
_WORDS = frozenset(
    "return else do throw case goto new delete sizeof typedef using const struct class "
    "public private protected operator typename co_return and or not".split()
)
#: What may stand between `<` and `>` where the two hold a template's arguments.
_ARGUMENTS = re.compile(r"<(?:[\w\s:,*&]|<(?:[\w\s:,*&]|<[\w\s:,*&]*>)*>)*>(?=\s*(?:\(|\{|::|[A-Za-z_]))")

_WRITTEN = re.compile(
    r"\btemplate\s*<([^<>]*)>\s*((?:(?:inline|constexpr|friend)\s+)*[A-Za-z_][\w\s:*]*?(?:<[^;{}()]*>\s*)?[&*\s]*)"
    r"\boperator\s*(\(\s*\)|\[\s*\]|[-+*/%&|^<>=!]+)\s*\(([^;{}()]*)\)"
    r"(\s*(?:const\b|noexcept\b)?\s*(?:noexcept\b)?\s*)\{"
)


class _Tokens:
    """The text in tokens, with which operators have something on their left."""

    def __init__(self, text: str) -> None:
        self.all: "list[tuple[str, int, int]]" = []
        at = 0
        skipped = {one.start(): one.end() for one in _ARGUMENTS.finditer(text)}
        while (one := _TOKEN.search(text, at)) is not None:
            word, start, end = one.group(), one.start(), one.end()
            if word == "<" and start in skipped and self.all and re.match(r"[A-Za-z_]", self.all[-1][0]):
                word, end = text[start: skipped[start]], skipped[start]
            at = end
            if word.startswith(("//", "/*")):
                continue
            if word == "#" and text[:start].rpartition("\n")[2].strip() == "":
                while (line := text.find("\n", at)) >= 0 and text[line - 1] == "\\":
                    at = line + 1
                at = len(text) if line < 0 else line
                continue
            self.all.append((word, start, end))
        #: For each bracket, the one it goes with.
        self.pair: "dict[int, int]" = {}
        open_: "list[int]" = []
        #: Whether an operand ends at each token.
        self.ends: "list[bool]" = []
        for index, (word, _start, _end) in enumerate(self.all):
            if word in "([{" and len(word) == 1:
                open_.append(index)
            elif word in ")]}" and len(word) == 1 and open_:
                self.pair[index] = open_[-1]
                self.pair[open_.pop()] = index
            first = word[0]
            ended = first in "\"'" or first.isdigit() or word == "]" or (first == "." and len(word) > 1)
            if first.isalpha() or first == "_":
                ended = word not in _WORDS
            elif first == "<" and len(word) > 2 and word[-1] == ">":
                ended = True
            elif word == ")":
                ahead = self.pair.get(index, 0) - 1
                ended = ahead < 0 or self.all[ahead][0] not in ("if", "while", "for", "switch")
            elif word in ("++", "--"):
                ended = bool(self.ends) and self.ends[-1]
            self.ends.append(ended)

    def between(self, index: int) -> bool:
        """Whether the operator there has an operand on its left."""

        return index > 0 and self.ends[index - 1]

    def right(self, index: int, level: int) -> int:
        """The last token of what stands right of the operator at `index`."""

        at = index + 1
        while at < len(self.all):
            word = self.all[at][0]
            if word in ("(", "[", "{"):
                at = self.pair.get(at, len(self.all)) + 1
                continue
            if word in (")", "]", "}", ";", ","):
                break
            if self.between(at) and word in _LEVEL:
                other = _LEVEL[word]
                if other < level or (other == level and level != _GIVES):
                    break
            at += 1
        return at - 1

    def left(self, index: int, level: int) -> int:
        """The first token of what stands left of the operator at `index`."""

        at = index - 1
        while at >= 0:
            word = self.all[at][0]
            if word in (")", "]", "}"):
                if word == "}" or at not in self.pair:
                    break
                ahead = self.pair[at] - 1
                if ahead >= 0 and self.all[ahead][0] in ("if", "while", "for", "switch"):
                    break
                at -= 1 + at - self.pair[at]
                continue
            if word in ("(", "[", "{", ";", ",", "return", "else", "do", "throw", "case"):
                break
            if self.between(at) and word in _LEVEL:
                other = _LEVEL[word]
                if other < level or (other == level and level == _GIVES):
                    break
            if word in ("?", ":") and level > _LEVEL["?"]:
                break
            at -= 1
        return at + 1

    def reached(self, index: int) -> int:
        """The first token of the name, or the chain of them, ending there."""

        at = index
        while at >= 0:
            while at >= 0 and self.all[at][0] in (")", "]"):
                if at not in self.pair:
                    return index + 1
                at = self.pair[at] - 1
            if at >= 0 and re.match(r"[A-Za-z_]", self.all[at][0]) and self.all[at][0] not in _WORDS:
                at -= 1
            if at >= 0 and self.all[at][0] in (".", "->", "::"):
                at -= 1
                continue
            break
        return at + 1


def _said(kind: "str | None") -> str:
    """A type with nothing said of how it is held."""

    return re.sub(r"\s+", "", re.sub(r"\b(?:const|volatile|struct|class)\b|&", " ", kind or ""))


class _Each:
    """One template operator of one class."""

    def __init__(self, holder: str, sign: str, answers: str, declared: str) -> None:
        self.holder, self.sign, self.declared = holder, sign, declared
        self.itself = _said(answers) == holder
        self.name = ""
        #: What the class's own of that name take, and whether each answers
        #: the class.
        self.beside: "list[str]" = []
        self.beside_itself = True


def _refused(F, text: str, at: int, each: _Each, why: str) -> Exception:
    return F.CppTranslationError(
        "<c++>", F._line_of(text, at),
        f"{each.holder} has an `operator{each.sign}` that is a template, and {why}",
    )


def _type(F, text: str, expression: str, at: int, all_of: "list[_Each]") -> str:
    """What an expression is, said plainly, or nothing where it is not read."""

    expression = expression.strip()
    while (
        expression.startswith("(") and F._closing_paren(expression, 0) == len(expression) - 1
    ):
        expression = expression[1:-1].strip()
    if re.match(r'(?:u8|[uUL])?"', expression) and re.fullmatch(r'(?:u8)?(?:"(?:\\.|[^"\\])*"\s*)+', expression):
        return "char*"
    built = re.match(r"([A-Za-z_][\w:]*\s*(?:<[^;{}()]*>)?)\s*\{", expression)
    if built is not None and expression.endswith("}"):
        return _said(built.group(1))
    made = re.match(rf"(?s)(.*)(?:\.|->)({PREFIX}\w+|operator\s*[^\w\s(]+)\s*\(", expression)
    if made is not None and F._closing_paren(expression, made.end() - 1) == len(expression) - 1:
        held = _type(F, text, made.group(1), at, all_of).rstrip("*")
        for each in all_of:
            if each.holder != held:
                continue
            if each.name == made.group(2):
                return held if each.itself else ""
            if f"operator{each.sign}" == re.sub(r"\s", "", made.group(2)):
                return held if each.beside_itself else ""
        return ""
    tokens = _Tokens(expression)
    lowest, where = 99, -1
    index = 0
    while index < len(tokens.all):
        word = tokens.all[index][0]
        if word in ("(", "[", "{"):
            index = tokens.pair.get(index, index) + 1
            continue
        if word in _LEVEL and tokens.between(index) and _LEVEL[word] <= lowest:
            lowest, where = _LEVEL[word], index
        index += 1
    if where > 0:
        sign = tokens.all[where][0]
        held = _type(F, text, expression[: tokens.all[where][1]], at, all_of)
        for each in all_of:
            if each.sign == sign and each.holder == held:
                return held if each.itself and each.beside_itself else ""
    own = re.fullmatch(r"(?:this\s*->\s*)?([A-Za-z_]\w*)", expression)
    read = None
    if own is not None:
        around = F._class_around(text, at)
        if around is not None and expression != "this":
            read = F._member_result(text, around[1], rf"{own.group(1)}\s*[;=\[]")
            if read and own.group(1) == expression and F._deduced_type(expression, text[:at], at):
                read = None
    read = read or F._deduced_type(expression, text, at)
    return _said(read)


def _found(F, text: str) -> "tuple[str, list[_Each]]":
    """Each template operator given its name, and all there are."""

    all_of: "list[_Each]" = []
    at = 0
    while (one := _WRITTEN.search(text, at)) is not None:
        at = one.end()
        if (
            F._depth_at(text, one.start()) <= 0
            or "friend" in one.group(2)
            or F._inside_a_template_pattern(text, one.start())
        ):
            continue
        around = F._class_around(text, one.start())
        if around is None:
            continue
        sign = re.sub(r"\s", "", one.group(3))
        named = F._OPERATOR_NAMES.get(sign)
        parts = [each for each in F._split_arguments(one.group(4)) if each.strip()]
        if named is None or (sign != "()" and len(parts) != 1):
            continue
        name = PREFIX + named[len("op_"):]
        span = F._class_span(text, around[1])
        if span is not None and re.search(rf"\b{name}\b", text[span[0]: span[1]]):
            raise _refused(
                F, text, one.start(), _Each(around[1], sign, "", ""),
                "another beside it; py2bin tells one template from what is written out, "
                "and not two of them from each other",
            )
        begin = one.start(2) + len(one.group(2))
        end = one.start(4) - 1
        text = text[:begin] + name + text[end:]
        at = begin
    kept = rf"\b(?:template|{F._WAITING_TEMPLATE}|{F._LATER_TEMPLATE})\s*<[^<>]*>\s*([^;{{}}()]*?)\b({PREFIX}\w+)\s*\(([^;{{}}()]*)\)"
    signs = {PREFIX + word[len("op_"):]: sign for sign, word in F._OPERATOR_NAMES.items()}
    for one in re.finditer(kept, text):
        if F._inside_a_template_pattern(text, one.start()):
            continue
        around = F._class_around(text, one.start())
        if around is None or one.group(2) not in signs:
            continue
        each = _Each(around[1], signs[one.group(2)], one.group(1), one.group(3))
        each.name = one.group(2)
        span = F._class_span(text, around[1])
        inside = text[span[0]: span[1]] if span is not None else ""
        for other in re.finditer(
            rf"([A-Za-z_][\w\s:*]*?[&*\s]*)\boperator\s*{r'\s*'.join(map(re.escape, each.sign))}\s*\(([^;{{}}()]*)\)", inside
        ):
            taken = F._parameter_types(other.group(2))
            each.beside.extend(_said(kind) for kind in taken[:1])
            each.beside_itself = each.beside_itself and _said(other.group(1)) == each.holder
        # As `_parameter_types` says them, and as they are written.
            each.beside.append(_said(re.sub(r"[A-Za-z_]\w*\s*$", "", other.group(2)) if re.search(r"[\s*&][A-Za-z_]\w*\s*$", other.group(2)) else other.group(2)))
        all_of.append(each)
    return text, all_of


def _items(text: str) -> "list[tuple[int, int]]":
    """Where each thing said at file scope starts and ends."""

    spans, depth, begin = [], 0, 0
    for word, start, end in _Tokens(text).all:
        if word in "([{" and len(word) == 1:
            depth += 1
        elif word in ")]}" and len(word) == 1:
            depth -= 1
        if depth == 0 and word in (";", "}"):
            spans.append((begin, end))
            begin = end
    return spans


def _names(text: str, all_of: "list[_Each]") -> "re.Pattern[str]":
    """What is an object of one of the classes, or answers one, by name."""

    holders = "|".join(re.escape(each.holder) for each in all_of)
    names = set(re.findall(rf"\b(?:{holders})\b[\s*&>]*\b([A-Za-z_]\w*)\s*[;=,(){{\[:]", text))
    for more in re.findall(rf"\b(?:{holders})\b[\s*&]*[A-Za-z_]\w*((?:\s*=[^;,]*)?(?:,[^;(){{}}]*)+);", text):
        names.update(re.findall(r"[A-Za-z_]\w*", more))
    return re.compile(
        rf"\b(?:{holders}|this|{PREFIX}\w+|{'|'.join(map(re.escape, sorted(names))) or holders})\b"
    )


def _one_use(
    F, text: str, all_of: "list[_Each]", names, begin: int, stop: int
) -> "tuple[str, int] | None":
    """The text with the first use not yet written as a call written as one."""

    tokens = _Tokens(text[begin:stop])
    tokens.all = [(word, begin + start, begin + end) for word, start, end in tokens.all]
    signs = {each.sign for each in all_of}
    waiting: "set[str]" = set()
    for head in re.finditer(r"\btemplate\s*<([^<>]*)>", text[begin:stop]):
        waiting |= {one.split("=")[0].split()[-1] for one in head.group(1).split(",") if one.split("=")[0].split()}
    for index, (word, start, _end) in enumerate(tokens.all):
        sign = {"(": "()", "[": "[]"}.get(word, word)
        if sign not in signs or not tokens.between(index):
            continue
        if sign in ("()", "[]"):
            first = tokens.reached(index - 1)
            if first >= index or index not in tokens.pair:
                continue
            shut = tokens.pair[index]
            ahead = tokens.all[first - 1][0] if first else ";"
            # `Log out(5)` and `Log operator()(...)`, which say what a name is.
            if ahead == "operator" or (re.match(r"[A-Za-z_]", ahead) and ahead not in _WORDS) or (
                ahead[0] == "<" and len(ahead) > 2
            ):
                continue
            if ahead in ("*", "&") and first > 1 and tokens.between(first - 1) and any(
                each.holder == tokens.all[first - 2][0] for each in all_of
            ):
                continue
            left = text[tokens.all[first][1]: tokens.all[index - 1][2]]
            right = text[tokens.all[index][2]: tokens.all[shut][1]]
            last = shut
            if any(each.holder == left.strip() for each in all_of):
                continue
        else:
            level = _LEVEL[word]
            first, last = tokens.left(index, level), tokens.right(index, level)
            if first >= index or last <= index:
                continue
            left = text[tokens.all[first][1]: tokens.all[index - 1][2]]
            right = text[tokens.all[index + 1][1]: tokens.all[last][2]]
            if tokens.all[index - 1][0] == "operator" or tokens.all[first][0] in ("typedef", "using", "case"):
                continue
            if word == "=" and (
                re.search(r"[\w>\]]\s+[A-Za-z_]", left) or any(
                    tokens.between(n) and tokens.all[n][0] in _LEVEL
                    for n in range(first, index)
                    if not any(o < n < tokens.pair.get(o, 0) for o in range(first, n) if tokens.all[o][0] in "([")
                )
            ):
                continue
        if names.search(left) is None:
            continue
        held = _type(F, text, left, start, all_of)
        if not held and word == "=":
            tail = re.search(r"([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*$", left)
            for each in all_of:
                if each.sign == "=" and tail is not None and re.search(
                    rf"\b{re.escape(each.holder)}\b[\s*&>]*\b{tail.group(1)}\b", text
                ):
                    raise _refused(F, text, start, each, f"what `{left.strip()}` is was not read")
        for each in all_of:
            if each.sign != sign or each.holder != held:
                continue
            given = _type(F, text, right, start, all_of) if right.strip() and sign != "()" else ""
            if word == "=":
                if right.lstrip().startswith("{"):
                    break
                if not given:
                    raise _refused(F, text, start, each, f"what `{right.strip()}` is was not read")
                if given == held:
                    if "&" in each.declared and "const" not in each.declared:
                        raise _refused(
                            F, text, start, each,
                            "takes a reference that is not const: which of it and the copy "
                            f"`{left.strip()} = {right.strip()}` calls is not worked out",
                        )
                    break
            own = False
            if each.beside and waiting & set(re.findall(r"[A-Za-z_]\w*", given)):
                # Which of them it is turns on what the template around it is
                # written out for, so it is asked again once it is.
                break
            if each.beside:
                if not given:
                    raise _refused(F, text, start, each, f"what `{right.strip()}` is was not read")
                own = given in each.beside
                if own and word == "=":
                    break
            moved = re.search(r"\+\+|--|\(", left) and re.search(r"\+\+|--|\(", right)
            if word == "=" and moved:
                raise _refused(F, text, start, each, "both sides of the `=` do something; write one of them first")
            plain = re.fullmatch(r"[A-Za-z_][\w.]*|(?s:.*)\)", left.strip()) and not re.match(r"[*&!~-]", left.strip()) and (
                sign in ("()", "[]") or not any(
                    tokens.between(n) and tokens.all[n][0] in _LEVEL for n in range(first, index)
                )
            )
            spelled = left.strip() if plain else f"({left.strip()})"
            called = f"operator{each.sign}" if own else each.name
            written = f"{spelled}.{called}({right.strip()})"
            whole = tokens.all[first][1], tokens.all[last][2]
            return (
                f"{text[: whole[0]]}{written}{text[whole[1]:]}",
                len(written) - (whole[1] - whole[0]),
            )
    return None


def written_as_calls(text: str, F) -> str:
    """Every template operator a member template, and what uses one a call of it."""

    if PREFIX not in text and _WRITTEN.search(text) is None:
        return text
    text, all_of = _found(F, text)
    if not all_of:
        return text
    names, moved = _names(text, all_of), 0
    for begin, end in _items(text):
        begin, end = begin + moved, end + moved
        if names.search(text, begin, end) is None:
            continue
        while (after := _one_use(F, text, all_of, names, begin, end)) is not None:
            text, grown = after
            end, moved = end + grown, moved + grown
    return text
