"""Operators a program writes for an enumeration.

    enum class Flag { A = 1, B = 2 };
    Flag operator|(Flag a, Flag b) { ... }            Flag both = Flag::A | Flag::B;

An enumeration has no members for one to become, so each is a function under
a name, and an expression using it is a call of that. Which are used is read
from the type of what stands beside the sign; the tighter signs come first,
as they do in C++.
"""

from . import patterns as re

PREFIX = "__py2bin_enum_"
_WORD = {
    "~": "not", "!": "no", "-": "minus", "+": "plus", "*": "by", "/": "over", "%": "rest", "&": "and",
    "|": "or", "^": "xor", "<<": "shl", ">>": "shr", "==": "eq", "!=": "ne", "<": "lt", ">": "gt",
    "<=": "le", ">=": "ge", "&&": "both", "||": "either", "++": "next", "--": "before",
}
_WORD.update({f"{sign}=": f"{_WORD[sign]}_to" for sign in ("|", "&", "^", "+", "-", "*", "/", "%", "<<", ">>")})
_TIGHTEST_FIRST = (
    ("*", "/", "%"), ("+", "-"), ("<<", ">>"), ("<", ">", "<=", ">="), ("==", "!="),
    ("&",), ("^",), ("|",), ("&&",), ("||",),
    ("|=", "&=", "^=", "+=", "-=", "*=", "/=", "%=", "<<=", ">>="),
)
_ENUM = re.compile(r"\benum\s+(?:class\s+|struct\s+)?([A-Za-z_]\w*)\s*(?::[^;{}()]*)?\{")
_SIGNS = "|".join(re.escape(one) for one in sorted(_WORD, key=len, reverse=True))
_DEFINED = re.compile(
    rf"(?<![\w.>])((?:(?:inline|constexpr|static|friend|const)\s+)*[A-Za-z_][\w:]*(?:\s*&)?)\s*\boperator\s*({_SIGNS})\s*\("
)
_NAME = re.compile(r"[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*")


def _operand_after(bare: str, at: int, F) -> int:
    """Where the operand starting at `at` ends, or -1."""

    while at < len(bare) and (bare[at].isspace() or bare[at] in "*~!-+&"):
        at += 1
    cast = re.compile(r"\(\s*(?:const\s+)?[A-Za-z_][\w:]*(?:\s*\*)*\s*\)\s*(?=[\w(~])").match(bare, at)
    if cast is not None:
        return _operand_after(bare, cast.end(), F)
    named = _NAME.match(bare, at) or re.compile(r"\d[\w.]*").match(bare, at)
    if named is not None:
        at = named.end()
        angles = re.compile(r"\s*<[^<>;{}()]*>(?=\s*\()").match(bare, at)
        at = angles.end() if angles is not None else at
    elif bare[at: at + 1] != "(":
        return -1
    while True:
        more = re.compile(r"\s*(\(|\[|\{|(?:\.|->)\s*[A-Za-z_]\w*)").match(bare, at)
        if more is None or more.group(1) == "{" and named is None:
            return at
        if more.group(1) == "(":
            at = F._closing_paren(bare, more.start(1)) + 1
            if at <= 0:
                return -1
        elif more.group(1) == "[":
            at = bare.find("]", more.end()) + 1
            if at <= 0:
                return -1
        elif more.group(1) == "{":
            return at
        else:
            at = more.end()


def _operand_before(bare: str, at: int, F) -> int:
    """Where the operand ending at `at` starts, or -1."""

    end = at
    while end and bare[end - 1].isspace():
        end -= 1
    begin = end
    while begin:
        last = bare[begin - 1]
        if last in ")]":
            depth, begin = 1, begin - 1
            while begin and depth:
                begin -= 1
                depth += (bare[begin] in ")]") - (bare[begin] in "([")
            if depth:
                return -1
            ahead = bare[:begin].rstrip()
            if ahead and (ahead[-1].isalnum() or ahead[-1] in "_)]>") and re.search(
                r"\b(?:return|case|if|while|switch|for)$", ahead
            ) is None:
                begin = len(ahead)
                if ahead[-1] == ">":
                    opened = ahead.rfind("<")
                    if opened < 0 or re.search(r"\w$", ahead[:opened].rstrip()) is None:
                        return end if begin == end else -1
                    begin = len(ahead[:opened].rstrip())
                continue
            break
        if last.isalnum() or last == "_":
            while begin and (bare[begin - 1].isalnum() or bare[begin - 1] == "_"):
                begin -= 1
            ahead = bare[:begin].rstrip()
            step = 2 if ahead.endswith(("->", "::")) else 1 if ahead.endswith(".") else 0
            if not step:
                break
            begin = len(ahead) - step
            while begin and bare[begin - 1].isspace():
                begin -= 1
            continue
        return -1
    # `(int)a | b`: the cast is of `a` alone.
    while (cast := re.search(r"(\w*)\s*(\(\s*(?:const\s+)?[A-Za-z_][\w:\s]*[*\s]*\))\s*$", bare[:begin])) is not None and (
        cast.group(1) in ("", "return", "case")
    ):
        begin = cast.start(2)
    # `*p | b`: a star with nothing before it to multiply.
    ahead = bare[:begin].rstrip()
    while ahead.endswith("*") and re.search(r"(?:[(,=;{}|&^+\-<>?:!]|\breturn)\s*\**$", ahead):
        begin = len(ahead) - 1
        ahead = bare[:begin].rstrip()
    return begin if begin < end else -1


def as_functions(text: str, F) -> str:
    if "enum" not in text or "operator" not in text:
        return text
    bare = F._without_literals(text)
    enums = {one.group(1) for one in _ENUM.finditer(bare)}
    if not enums:
        return text
    #: (sign, how many it takes) to what each takes and answers.
    forms: "dict[tuple[str, int], list[tuple[list[str], str, str]]]" = {}
    edits = []
    for one in _DEFINED.finditer(bare):
        shut = F._closing_paren(bare, one.end() - 1)
        if shut < 0 or re.search(r"\btemplate\s*<[^;{}]*>\s*$", bare[max(0, one.start() - 300): one.start()]):
            continue
        takes = []
        for each in F._split_arguments(bare[one.end(): shut]):
            each = re.sub(r"\b(?:const|enum)\b|&", " ", each.partition("=")[0])
            takes.append(" ".join(each.split()))
        kinds = [each.rsplit(" ", 1)[0] if " " in each and each.rsplit(" ", 1)[1] not in F._TYPE_WORDS else each for each in takes]
        if not any(kind in enums for kind in kinds) or not all(
            kind in enums or F._TYPE_WORDS.issuperset(kind.split()) for kind in kinds
        ) or F._enclosing_class(text, one.start()) is not None:
            continue
        name = f"{PREFIX}{_WORD[one.group(2)]}__{'_'.join('_'.join(kind.split()) for kind in kinds)}"
        answers = re.sub(r"\b(?:inline|constexpr|static|friend|const)\b|&", " ", one.group(1)).strip()
        held = forms.setdefault((one.group(2), len(kinds)), [])
        if (kinds, name, answers) not in held:
            held.append((kinds, name, answers))
        edits.append((one.start(), one.end() - 1, f"{one.group(1).replace('friend', ' ')} {name}"))
    if not forms:
        return text
    #: What an enumerator said without its enumeration is one of.
    listed: "dict[str, str]" = {}
    for one in _ENUM.finditer(bare):
        if re.match(r"enum\s+(?:class|struct)\b", one.group(0)) is None:
            for each in F._split_arguments(bare[one.end(): F._matching(bare, one.end() - 1) - 1]):
                if each.strip():
                    listed[each.partition("=")[0].strip()] = one.group(1)
    for start, end, fresh in reversed(edits):
        text = text[:start] + fresh + text[end:]
    answered = {name: answers for held in forms.values() for _kinds, name, answers in held}

    def kind_of(value: str, at: int) -> str:
        value = value.strip()
        while value.startswith("(") and F._closing_paren(value, 0) == len(value) - 1:
            value = value[1:-1].strip()
        called = re.match(r"([A-Za-z_]\w*)\s*\(", value)
        if called is not None and F._closing_paren(value, called.end() - 1) == len(value) - 1:
            if called.group(1) in answered:
                return answered[called.group(1)]
            if called.group(1) in enums:
                return called.group(1)
        said = re.match(r"([A-Za-z_]\w*)\s*::\s*[A-Za-z_]\w*$", value) or re.match(
            r"static_cast\s*<\s*([A-Za-z_]\w*)\s*>\s*\(", value
        ) or re.match(r"\(\s*([A-Za-z_]\w*)\s*\)\s*[\w(]", value)
        if said is not None and said.group(1) in enums:
            return said.group(1)
        if value in listed and not F._deduced_type(value, text, at):
            return listed[value]
        if re.match(r"\(\s*(?:unsigned\s+)?(?:int|char|long|short|bool|double|float|unsigned)\s*\)", value):
            return "int"
        held = F._deduced_type(value, text, at) or ""
        return " ".join(re.sub(r"\b(?:const|constexpr|inline|static|volatile|enum)\b|&", " ", held).split())

    def chosen(sign: str, kinds: "list[str]") -> "str | None":
        for wants, name, _answers in forms.get((sign, len(kinds)), ()):
            if all(
                want == kind or want not in enums and kind not in enums and F._TYPE_WORDS.issuperset(kind.split()) and kind
                for want, kind in zip(wants, kinds)
            ):
                return name
        return None

    for sign in ("~", "!", "-", "+", "++", "--", "*"):
        if (sign, 1) not in forms:
            continue
        at = 0
        looks = re.compile(rf"(?<![\w)\]&|<>=+\-*]){re.escape(sign)}(?!=)" if sign in "+-*" else re.escape(sign) + r"(?!=)")
        while (one := looks.search(F._without_literals(text), at)) is not None:
            bare = F._without_literals(text)
            at = one.end()
            ends = _operand_after(bare, one.end(), F)
            if ends < 0 or re.search(r"\boperator\s*$", bare[: one.start()]):
                continue
            value = text[one.end(): ends]
            if (name := chosen(sign, [kind_of(value, one.start())])) is not None:
                text = f"{text[: one.start()]}{name}({value.strip()}){text[ends:]}"
                at = one.start() + len(name) + 1
    for level in _TIGHTEST_FIRST:
        signs = [sign for sign in level if (sign, 2) in forms]
        if not signs:
            continue
        looks = re.compile(
            rf"(?<![<>=!&|^+\-*/%])({'|'.join(re.escape(one) for one in sorted(signs, key=len, reverse=True))})(?![=<>&|])"
        )
        at = 0
        while (one := looks.search(bare := F._without_literals(text), at)) is not None:
            at = one.end()
            begins, ends = _operand_before(bare, one.start(), F), _operand_after(bare, one.end(), F)
            if begins < 0 or ends < 0:
                continue
            left, right = text[begins: one.start()].strip(), text[one.end(): ends].strip()
            if one.group(1).endswith("=") and level[0] == "|=":
                # What is given is everything to its right.
                stop = one.end()
                while stop < len(bare) and bare[stop] not in ";,)":
                    stop = F._closing_paren(bare, stop) + 1 if bare[stop] == "(" else stop + 1
                ends, right = stop, text[one.end(): stop].strip()
            first = kind_of(left, begins)
            if first not in enums and not any(
                wants[0] not in enums for wants, _name, _answers in forms[(one.group(1), 2)]
            ):
                continue
            if (name := chosen(one.group(1), [first, kind_of(right, begins)])) is not None:
                text = f"{text[:begins]}{name}({left}, {right}){text[ends:]}"
                at = begins + len(name) + 1
    return text


_ANSWERS_A_REFERENCE = re.compile(
    r"(?<![\w.>])((?:(?:unsigned|signed|long|short)\s+)*[A-Za-z_][\w:]*)\s*&\s*(?:[A-Za-z_][\w:]*|operator\s*[^\w\s(]+)\s*\("
)
_ASSIGNS_AND_ANSWERS = re.compile(
    r"\breturn\s+(\(?\s*)([A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*)(\s*(?:[-+*/%&|^]|<<|>>)?=(?!=)[^;{}]+);"
)


def assigned_then_answered(text: str, F) -> str:
    """`return a = a | b;` for a number answered by reference: what is
    answered is `a`, and C's assignment is only its value."""

    if "&" not in text or _ASSIGNS_AND_ANSWERS.search(text) is None:
        return text
    bare = F._without_literals(text)
    enums = {one.group(1) for one in _ENUM.finditer(bare)}
    edits = {}
    for head in _ANSWERS_A_REFERENCE.finditer(bare):
        kind = head.group(1).rpartition("::")[2].split()
        if not (F._TYPE_WORDS.issuperset(kind) or kind[-1] in enums):
            continue
        shut = F._closing_paren(bare, head.end() - 1)
        opens = re.compile(r"\s*(?:const\s*)?(?:noexcept\s*)?\{").match(bare, shut + 1) if shut > 0 else None
        if opens is None:
            continue
        for one in _ASSIGNS_AND_ANSWERS.finditer(bare, opens.end(), F._matching(bare, opens.end() - 1)):
            given = text[one.start(3): one.end(3)].rstrip()
            if one.group(1):
                if not given.endswith(")"):
                    continue
                given = given[:-1]
            edits[one.start()] = (one.end(), f"{{ {one.group(2)}{given}; return {one.group(2)}; }}")
    for start in sorted(edits, reverse=True):
        end, fresh = edits[start]
        text = text[:start] + fresh + text[end:]
    return text
