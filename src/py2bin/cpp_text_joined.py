"""Text joined to what is no string yet, said as the strings C++ makes.

`'(' + body` and `"no " + name` are operators whose left operand is no object,
and `i ? sep : ""` has one arm that is a string and one that becomes one. Each
says the same with the string written: `string(1, '(') + body`.

Read before anything else has been rewritten, with `std::` gone and each string
literal a plain one. Only where both operands are known for what they are; the
rest is left as it was written.
"""

from __future__ import annotations

import re

_JOINS = re.compile(r"(?<![+<>=!&|*/%^-])(\+|==|!=|<=|>=|<|>)(?![+=<>])")
_BRACES = re.compile(r"[{}]")
_WORD_AT_END = re.compile(r"[A-Za-z_]\w*$")
_BEFORE_A_VALUE = ("return", "throw", "case", "else", "do")
_PAIRS = {")": "(", "]": "[", "}": "{"}


def joined_as_text(text: str, F) -> str:
    bare = _quotes_kept(text, F._without_literals(text))
    if not re.search(r"\bclass\s+string\s*\{", bare):
        return text
    reader = _Reader(text, bare, F)
    puts: "list[tuple[int, int, str]]" = []
    for found in _JOINS.finditer(bare):
        begins = reader.operand_before(found.start(1), found.group(1) == "+")
        if begins is None:
            continue
        ends = found.start(1)
        while bare[ends - 1].isspace():
            ends -= 1
        kind = reader.kind(begins, ends)
        if kind is None or kind == "string" or (kind == "char" and found.group(1) != "+"):
            continue
        after = reader.operand_after(found.end(1))
        if after is None or reader.kind(*after) != "string":
            continue
        puts.append((begins, 0, "string(1, " if kind == "char" else "string("))
        puts.append((ends, 1, ")"))
    for found in re.finditer(r"\?", bare):
        arms = reader.arms(found.start())
        if arms is None:
            continue
        kinds = [reader.kind(*one) for one in arms]
        if sorted(map(str, kinds)) == ["chars", "string"]:
            begins, ends = arms[kinds.index("chars")]
            puts.append((begins, 0, "string("))
            puts.append((ends, 1, ")"))
    for at, _which, put in sorted(puts, key=lambda one: (one[0], -one[1]), reverse=True):
        text = text[:at] + put + text[at:]
    return text


_A_LITERAL = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'", re.S
)


def _quotes_kept(text: str, bare: str) -> str:
    """`bare` with each literal shown as its quotes and nothing between."""

    out = []
    at = 0
    for one in _A_LITERAL.finditer(text):
        if one.group()[0] == "/" or bare[one.start(): one.end()].strip():
            continue
        mark = one.group()[0]
        out.append(f"{bare[at: one.start()]}{mark}{'_' * (len(one.group()) - 2)}{mark}")
        at = one.end()
    out.append(bare[at:])
    return "".join(out)


class _Reader:
    """What an expression of the text is: a string, a character or some."""

    def __init__(self, text: str, bare: str, F) -> None:
        self.text = text
        self.bare = bare
        self.F = F
        self.functions = F._function_definitions(text)

    def trimmed(self, begins: int, ends: int) -> "tuple[int, int]":
        while begins < ends and self.bare[begins].isspace():
            begins += 1
        while ends > begins and self.bare[ends - 1].isspace():
            ends -= 1
        return begins, ends

    def opened(self, at: int) -> int:
        """Where the bracket that closes at `at` was opened, or -1."""

        depth = 0
        for index in range(at, max(-1, at - 4000), -1):
            letter = self.bare[index]
            if letter in ")]}":
                depth += 1
            elif letter in "([{":
                depth -= 1
                if depth == 0:
                    return index if _PAIRS[self.bare[at]] == letter else -1
        return -1

    def closed(self, at: int) -> int:
        """Just past the bracket closing the one at `at`, or -1."""

        depth = 0
        for found in re.compile(r"[()\[\]{}]").finditer(self.bare, at):
            depth += 1 if found.group() in "([{" else -1
            if depth == 0:
                return found.end()
        return -1

    def operand_before(self, at: int, joins: bool) -> "int | None":
        """Where the operand left of an operator begins, or None.

        None as well where it is the right operand of something binding as
        tightly, which has what is before it for its left.
        """

        bare = self.bare
        while at > 0 and bare[at - 1].isspace():
            at -= 1
        if at == 0:
            return None
        if bare[at - 1] in "\"'":
            begins = bare.rfind(bare[at - 1], 0, at - 1)
        elif not joins:
            return None  # compared, only a literal has the string on its right
        else:
            begins = self.steps_back(at)
        if begins is None or begins < 0:
            return None
        while True:
            before = begins
            while before > 0 and bare[before - 1].isspace():
                before -= 1
            last = bare[before - 1: before]
            word = _WORD_AT_END.search(bare[max(0, before - 40): before])
            if word is not None:
                return begins if word.group() in _BEFORE_A_VALUE else None
            if last == ")":
                opens = self.opened(before - 1)
                if opens < 0 or self.F._TYPE_WORDS.isdisjoint(
                    re.findall(r"\w+", bare[opens:before])
                ):
                    return None
                begins = opens  # a cast
                continue
            if last == "*":
                ahead = bare[: before - 1].rstrip()[-1:]
                if ahead and ahead in "(,=?:{;":
                    begins = before - 1
                    continue
                return None
            return begins if last and last in "(,=?:{;&|<>[!}" else None

    def steps_back(self, at: int) -> "int | None":
        """A name, a call or a subscript and what it is reached through."""

        bare = self.bare
        while True:
            if bare[at - 1] in ")]":
                at = self.opened(at - 1)
                if at < 0:
                    return None
                if bare[at] == "(" and bare[at - 1: at] == ">":
                    angle = re.search(r"\bstatic_cast\s*<\s*[\w\s*]+>$", bare[max(0, at - 80): at])
                    return None if angle is None else at - len(angle.group())
                if not re.search(r"[\w)\]]$", bare[max(0, at - 1): at]):
                    return at
                word = _WORD_AT_END.search(bare[max(0, at - 80): at])
                if word is not None and word.group() in (*_BEFORE_A_VALUE, "if", "while", "for"):
                    return at
                continue
            word = _WORD_AT_END.search(bare[max(0, at - 200): at])
            if word is None:
                return None
            at -= len(word.group())
            reached = re.search(r"(?:\.|->|::)\s*$", bare[max(0, at - 8): at])
            if reached is None:
                return at
            at -= len(reached.group())

    def operand_after(self, at: int) -> "tuple[int, int] | None":
        bare = self.bare
        while at < len(bare) and bare[at].isspace():
            at += 1
        begins = at
        if bare[at: at + 1] == '"':
            return None
        if bare[at: at + 1] == "'":
            return None
        if bare[at: at + 1] == "*":
            at += 1
        if bare[at: at + 1] == "(":
            at = self.closed(at)
            if at < 0:
                return None
        else:
            word = re.compile(r"[A-Za-z_]\w*").match(bare, at)
            if word is None:
                return None
            at = word.end()
        while True:
            more = re.compile(r"\s*(?:(?:\.|->|::)\s*[A-Za-z_]\w*|([(\[]))").match(bare, at)
            if more is None:
                return begins, at
            at = more.end()
            if more.group(1):
                at = self.closed(more.end() - 1)
                if at < 0:
                    return None

    def arms(self, at: int) -> "tuple[tuple[int, int], tuple[int, int]] | None":
        """The two arms of the conditional whose `?` is at `at`."""

        bare = self.bare
        depth = waiting = 0
        parted = -1
        for index in range(at + 1, min(len(bare), at + 4000)):
            letter = bare[index]
            if letter in "([{":
                depth += 1
            elif letter in ")]}":
                depth -= 1
            elif depth == 0 and letter == "?":
                waiting += 1
            elif depth == 0 and letter == ":" and ":" not in (bare[index - 1], bare[index + 1]):
                waiting -= 1
                if waiting < 0:
                    if parted >= 0:
                        depth = -1
                    else:
                        parted, waiting = index, 0
            if depth < 0 or depth == 0 and letter in ",;":
                if parted < 0:
                    return None
                return self.trimmed(at + 1, parted), self.trimmed(parted + 1, index)
        return None

    def level(self, begins: int, ends: int) -> str:
        return self.F._outside_brackets(self.bare[begins:ends])

    def kind(self, begins: int, ends: int, deep: int = 0) -> "str | None":
        """`string`, `chars` for a `const char *`, `char`, or None."""

        begins, ends = self.trimmed(begins, ends)
        bare = self.bare
        if begins >= ends or deep > 12:
            return None
        said = bare[begins:ends]
        level = self.level(begins, ends)
        asked = level.find("?")
        if asked >= 0:
            arms = self.arms(begins + asked)
            if arms is None:
                return None
            kinds = {self.kind(*one, deep + 1) for one in arms}
            if kinds == {"string", "chars"}:
                return "string"
            return kinds.pop() if len(kinds) == 1 else None
        if re.search(r"==|!=|<|>(?<!->)|&&|\|\||(?<![=!<>])=(?!=)", re.sub(
            r"\bstatic_cast\s*<[^<>]*>", "", level
        )):
            return None
        plus = [
            one.start() for one in re.finditer(r"(?<=[\w)\]}\"'\s])\+(?![+=])", level)
            if level[one.start() - 1] != "+"
        ]
        if plus:
            first = self.kind(begins, begins + plus[0], deep + 1)
            if first in ("string", None):
                return first
            second = plus[1] if len(plus) > 1 else ends - begins
            after = self.kind(begins + plus[0] + 1, begins + second, deep + 1)
            return "string" if after == "string" else None
        if said[0] == "(" and self.closed(begins) == ends:
            return self.kind(begins + 1, ends - 1, deep + 1)
        if re.fullmatch(r'"[^"]*"(?:\s*"[^"]*")*', said):
            return "chars"
        if re.fullmatch(r"'[^']*'", said):
            return "char"
        cast = re.match(r"static_cast\s*<\s*([^<>]*)>\s*\(|\(\s*((?:const\s+)?char\s*\*?)\s*\)\s*[\w(]|(char)\s*\(", said)
        if cast is not None:
            return self.named(cast.group(1) or cast.group(2) or cast.group(3))
        if re.search(r"[-*/%&|^~!]", re.sub(r"->|^\*", "", level)):
            return None
        called = re.match(r"([A-Za-z_]\w*)\s*([({])", said)
        if called is not None:
            opens = begins + called.end() - 1
            shut = self.closed(opens)
            if called.group(1) == "string" and shut == ends:
                return "string"
            if called.group(2) == "{":
                return None
            if shut == ends:
                return self.answered(called.group(1), begins, deep)
        spelled = self.text[begins:ends]
        read = self.F._deduced_type(spelled, self.text, begins)
        if read is None:
            return self.always_answered(begins, ends)
        held = self.named(read)
        if held is None or held == self.named(
            self.F._deduced_type(spelled, self.in_scope(begins), begins)
        ):
            return held
        return None

    def always_answered(self, begins: int, ends: int) -> "str | None":
        """What `left->show()` answers where every `show` there is answers it.

        What `left` holds may be reached through a pointer class whose copy
        has not been written out yet.
        """

        opens = self.opened(ends - 1) if self.bare[ends - 1] == ")" else -1
        method = re.search(r"(?:\.|->)\s*([A-Za-z_]\w*)\s*$", self.bare[begins: max(opens, begins)])
        if method is None:
            return None
        answers = {
            self.named(one.group(1)) for one in re.finditer(
                rf"(?<![\w.>:])((?:const\s+)?[A-Za-z_]\w*(?:\s*<[^;{{}}()]*>)?[\s&*]+){method.group(1)}\s*\(",
                self.bare,
            )
            if one.group(1).split()[0] not in (*_BEFORE_A_VALUE, "new", "delete")
        }
        return answers.pop() if len(answers) == 1 else None

    def in_scope(self, at: int) -> str:
        """The text with what blocks closed before `at` declared blanked.

        The nearest declaration above a use is another block's as readily as
        its own: `{ string s; }` and then `'a' + s` with an `int s`.
        """

        masked = list(self.text)
        opened: "list[int]" = []
        for found in _BRACES.finditer(self.bare, 0, at):
            if found.group() == "{":
                opened.append(found.start())
                continue
            if not opened:
                break
            begins = opened.pop()
            ahead = self.bare[max(0, begins - 40): begins].rstrip()
            if not re.search(r"(?:[);{}]|\b(?:else|do|try|const|noexcept|override))$", ahead):
                continue  # a class, or the values of something
            if ahead.endswith(")"):
                begins = self.opened(self.bare.rindex(")", 0, begins))
                if begins < 0:
                    continue
            for index in range(begins + 1, found.start()):
                if masked[index] not in "\n{}()":
                    masked[index] = " "
        return "".join(masked)

    def named(self, held: "str | None") -> "str | None":
        plain = " ".join(re.sub(r"\bconst\b|&", " ", str(held or "")).replace("*", " * ").split())
        return {"string": "string", "char": "char", "char *": "chars"}.get(plain)

    def answered(self, name: str, at: int, deep: int) -> "str | None":
        """What a call of a name in scope at `at` answers."""

        held = None
        for held in re.finditer(
            rf"\bauto\s+{name}\s*=\s*\[", self.bare[:at]
        ):
            pass
        if held is not None:
            head = re.compile(
                r"[^\[\]]*\]\s*(?:\([^(){};]*\))?\s*(?:mutable\b\s*)?(?:->\s*([^{};]*?))?\s*\{"
            ).match(self.bare, held.end())
            if head is None:
                return None
            if head.group(1):
                return self.named(head.group(1))
            ends = self.closed(head.end() - 1) - 1
            answers = {
                self.kind(one.start(1), one.end(1), deep + 1)
                for one in re.compile(r"\breturn\b([^;]*);").finditer(self.bare, head.end(), ends)
            }
            return answers.pop() if len(answers) == 1 else None
        owner = self.F._enclosing_class(self.text, at)
        body = self.F._class_body_of(self.text, owner) if owner else None
        if body is not None:
            inside = self.bare[body.end(): self.closed(body.end() - 1)]
            method = re.search(
                rf"(?:^|[;{{}}:])\s*(?:(?:static|virtual|inline)\s+)*((?:const\s+)?[A-Za-z_]\w*[\s&*]+){name}\s*\(",
                inside,
            )
            if method is not None and method.group(1).split()[0] not in _BEFORE_A_VALUE:
                return self.named(method.group(1))
        if name in self.functions:
            return self.named(self.functions[name][0])
        return self.named(self.F._deduced_type(
            self.text[at: self.closed(self.bare.index("(", at))], self.text, at
        ))
