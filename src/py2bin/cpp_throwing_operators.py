"""Give an operator that can throw a name, and write each use of it as a call.

py2bin has no unwinder. An exception is a flag, and the exception pass puts a
test of it after every call that can set it - which it finds by the call's
name. `a + b` has no name to find: a class's `operator+` that throws left
with the flag set and nothing looked, so the statement carried on with
whatever the operator had handed back on its way out.

So before that pass runs, an operator whose body can throw becomes a method
with a name of its own, and each use of it becomes the call it always was:

    Big operator+(const Big &o) const { ... throw ...; }      z = x + y + w;
    Big __py2bin_op_add__Big(const Big &o) const { ... }      z = x.__py2bin_op_add__Big(y).__py2bin_op_add__Big(w);

From there on it is an ordinary method, and everything the exception pass
does for one - the test, the temporary, the destructors on the way out - it
does for this.

Which uses those are is read from the expression, not searched for: `x + y`
means the operator only where `x` is an object of the class, so each
statement of a function that could hold one is parsed, and the type of each
operand is asked. Where a type cannot be read and the operand could be such
an object, the program is refused rather than left to carry on past a throw.
"""

from __future__ import annotations

import re

#: What each renamed operator is called, by its symbol and how it is used.
_WORDS = {
    "+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod",
    "==": "eq", "!=": "ne", "<": "lt", ">": "gt", "<=": "le", ">=": "ge",
    "&": "bit_and", "|": "bit_or", "^": "bit_xor", "~": "compl", "!": "not",
    "=": "assign", "+=": "add_assign", "-=": "sub_assign", "*=": "mul_assign",
    "/=": "div_assign", "%=": "mod_assign", "&=": "and_assign",
    "|=": "or_assign", "^=": "xor_assign", "<<=": "shl_assign",
    ">>=": "shr_assign", "++": "inc", "--": "dec", "->": "arrow",
    "<<": "shl", ">>": "shr",
}
_UNARY_WORDS = {"-": "neg", "+": "plus", "*": "deref", "&": "address_of"}

#: The operators this does not name, and why each is left: the first two are
#: followed by the exception pass already, a stream's `<<` is followed as a
#: chain there, and the rest have a meaning a method call does not keep.
_FOLLOWED_ELSEWHERE = ("()", "[]")
_NOT_NAMED = {
    "&&": "its right side would always be evaluated",
    "||": "its right side would always be evaluated",
    ",": "a comma separates arguments wherever this would write one",
    "<=>": "the comparisons written from it are not followed",
    "->*": "it is not followed",
    ">>": "an extraction is read as a chain and is not followed",
    "new": "an allocation function is not a call on an object",
    "delete": "a deallocation function is not a call on an object",
    "new[]": "an allocation function is not a call on an object",
    "delete[]": "a deallocation function is not a call on an object",
    '""': "a literal operator is not a call on an object",
}

_PREFIX = "__py2bin_op_"
_CONVERSION = "__py2bin_conv_"
_A_NAMED_CALL = re.compile(r"(?<![\w])__py2bin_(?:op|conv)_\w+\s*\(")

_PUNCTUATION = (
    "<<=", ">>=", "<=>", "->*", "...", "->", "++", "--", "<<", ">>", "<=", ">=",
    "==", "!=", "&&", "||", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "::",
)

_TOKEN = re.compile(
    r"""
      (?P<space>\s+)
    | (?P<mark>\x00[^\x00]*\x00)
    | (?P<str>(?:u8|[uUL])?"(?:\\.|[^"\\\n])*")
    | (?P<chr>(?:u8|[uUL])?'(?:\\.|[^'\\\n])*')
    | (?P<num>\.?\d(?:[eEpP][+-]|[\w.'])*)
    | (?P<id>[A-Za-z_]\w*)
    | (?P<punct>"""
    + "|".join(re.escape(one) for one in _PUNCTUATION)
    + r"""|.)
    """,
    re.S | re.X,
)

_BINARY_LEVELS = [
    ("*", "/", "%"),
    ("+", "-"),
    ("<<", ">>"),
    ("<=>",),
    ("<", "<=", ">", ">="),
    ("==", "!="),
    ("&",),
    ("^",),
    ("|",),
    ("&&",),
    ("||",),
]
_ASSIGNMENTS = (
    "=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=",
)

_SPECIFIERS = frozenset(
    "const volatile static constexpr unsigned signed short long int char "
    "double float bool _Bool void struct class enum register thread_local "
    "extern inline mutable typename wchar_t char16_t char32_t char8_t auto".split()
)
_FUNDAMENTAL = frozenset(
    "unsigned signed short long int char double float bool _Bool void wchar_t "
    "char16_t char32_t char8_t".split()
)
_STATEMENT_WORDS = frozenset(
    "return throw goto break continue else do case default delete new sizeof "
    "co_return co_yield co_await typedef using this true false nullptr "
    "operator".split()
)
_CASTS = frozenset(
    "static_cast const_cast reinterpret_cast dynamic_cast".split()
)


class _Refused(Exception):
    def __init__(self, at: int, message: str) -> None:
        super().__init__(message)
        self.at = at
        self.message = message


class _Node:
    __slots__ = (
        "kind", "start", "end", "kids", "symbol", "name", "written", "typed",
        "asked", "wants", "via", "form", "own", "spelled",
    )

    def __init__(self, kind, start, end, kids=(), symbol="", name=""):
        self.kind = kind
        self.start = start
        self.end = end
        self.kids = list(kids)
        self.symbol = symbol
        self.name = name
        #: What this node is written as, where that is not what it was.
        self.written = None
        self.typed = None
        self.asked = False
        #: The named operator this use was written as a call of, and which
        #: shape of call.
        self.via = None
        self.form = ""
        #: What the place this stands in takes: a type's spelling, "bool"
        #: for a condition, "" where an object is taken as it is, and None
        #: where nothing here can say.
        self.wants = ""
        #: Whether this is a statement of its own.
        self.own = False
        #: Whether the conversion is written: under a cast.
        self.spelled = False


class _Operator:
    __slots__ = (
        "owner", "symbol", "kind", "returns", "parameters", "start", "end",
        "head", "body", "name", "throws", "qualified", "own", "free", "explicit",
    )


def _strip(spelled: str) -> str:
    """A type with the words that say nothing about which class it is taken off."""

    bare = re.sub(r"\b(?:const|volatile|struct|class|typename|mutable)\b", " ", spelled)
    return " ".join(bare.replace("&", " ").split())


def _taken_as(parameter: str) -> str:
    """The type of a parameter, its name and its default taken off."""

    spelled = re.sub(r"=.*$", "", parameter, flags=re.S).strip()
    named = re.search(r"([A-Za-z_]\w*)\s*$", spelled)
    words = re.sub(r"\b(?:const|volatile|struct|class)\b", " ", spelled)
    words = words.replace("&", " ").replace("*", " * ").split()
    if (
        named is not None
        and len(words) > 1
        and words[-1] == named.group(1)
        and words[-1] not in _FUNDAMENTAL
    ):
        spelled = spelled[: named.start(1)].strip()
    return " ".join(spelled.split())


def _mangled(spelled: str) -> str:
    made = re.sub(r"\*", " p ", spelled)
    made = re.sub(r"&", " r ", made)
    return "_".join(re.findall(r"\w+", made))


class _Unit:
    """One translation unit: what it declares, and the uses rewritten in it."""

    def __init__(self, text: str, filename: str, frontend) -> None:
        self.text = text
        self.filename = filename
        self.F = frontend
        self.bare = frontend._without_literals(text)
        self.classes = set(frontend._CLASS_NAMES)
        self.bases = dict(frontend._BASES)
        self.operators: "list[_Operator]" = []
        #: (class, symbol, kind) -> the operators of that class, as declared.
        self.by_class: "dict[tuple[str, str, str], list[_Operator]]" = {}
        #: (class or None, name) -> [(result, parameters)], every definition.
        self.functions: "dict[tuple[str | None, str], list[tuple[str, str]]]" = {}
        self.takes_its_bases: "dict[str, bool]" = {}
        self.named: "set[str]" = set()
        self.free: "set[str]" = set()
        self.chained: "set[str]" = set()
        self.spans = None
        self.strict = False
        self.levelled = None
        #: Whether what cannot be read is left as it stands: for a conversion
        #: that cannot throw, which C reports where it is not written.
        self.lenient = False
        #: symbol -> what each operator of two operands that is no member
        #: takes, where a conversion has to know of one.
        self.between: "dict[str, list[tuple[str, str]]]" = {}
        self.prototypes: "dict[str, list[str]]" = {}
        #: symbol -> (what is taken on each side, the operator), of those
        #: whose left operand is no object. See `name_what_is_between`.
        self.standing: "dict[str, list[tuple[str, str, _Operator]]]" = {}
        #: Whether the program is being read a second time.
        self.rereading = False

    # -- what the unit declares ------------------------------------------

    def owner_at(self, at: int) -> "str | None":
        """The class whose braces hold `at`, innermost; None outside every one."""

        if self.spans is None:
            self.spans = []
            for head in self.F._CLASS_HEAD.finditer(self.bare):
                try:
                    shut = self.F._matching(self.bare, head.end() - 1)
                except ValueError:
                    continue
                self.spans.append((head.end(), shut, head.group(2)))
        found = None
        for begin, end, name in self.spans:
            if begin > at:
                break
            if begin <= at < end:
                found = name
        return found

    def level(self) -> str:
        """The unit with everything inside a brace blanked: what the file declares."""

        if self.levelled is None:
            self.levelled = self.F._at_its_own_level(self.bare)
        return self.levelled

    def owner_of(self, match) -> "str | None":
        """The class a function found by `_every_body` is a member of."""

        owner = self.owner_at(match.start())
        if owner is None:
            qualified = re.search(
                r"([A-Za-z_]\w*)\s*::\s*~?[A-Za-z_]\w*\s*$", match.group(1)
            )
            if qualified is not None:
                owner = qualified.group(1)
        return owner

    _AN_OPERATOR = re.compile(
        r"(?<![\w.>])operator\s*"
        r"(\(\s*\)|\[\s*\]|new\s*\[\s*\]|delete\s*\[\s*\]|\"\"\s*\w+"
        r"|<=>|->\*|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|[-+*/%&|^~!=<>,]"
        r"|[A-Za-z_][\w\s*&:]*?)\s*"
        r"\(([^;{}()]*)\)\s*((?:const\b\s*|noexcept\b\s*|override\b\s*|final\b\s*|volatile\b\s*|&\s*)*)"
        r"(\{|;|=\s*(?:0|default|delete)\s*;)"
    )

    def read_operators(self) -> None:
        F = self.F
        text, bare = self.text, self.bare
        for found in self._AN_OPERATOR.finditer(bare):
            symbol = re.sub(r"\s+", " ", found.group(1).strip())
            if not re.match(r"[A-Za-z_]", symbol):
                symbol = symbol.replace(" ", "")
            elif symbol.startswith(("new", "delete")):
                symbol = symbol.replace(" ", "")
            one = _Operator()
            one.start = found.start()
            one.qualified = None
            ahead = bare[max(0, found.start() - 200): found.start()]
            scoped = re.search(r"([A-Za-z_]\w*)\s*::\s*$", ahead)
            head_start = found.start()
            if scoped is not None:
                one.qualified = scoped.group(1)
                head_start = found.start() - (len(ahead) - scoped.start())
                ahead = ahead[: scoped.start()]
            owner = one.qualified or self.owner_at(found.start())
            one.owner = owner
            cut = max(ahead.rfind(mark) for mark in ";{}")
            returns = ahead[cut + 1:]
            one.explicit = re.search(r"\bexplicit\b", returns) is not None
            returns = re.sub(r"\b(?:public|private|protected)\s*:(?!:)", " ", returns)
            returns = re.sub(
                r"\b(?:inline|virtual|static|explicit|friend|constexpr|extern)\b", " ", returns
            ).strip()
            one.head = head_start - len(ahead[cut + 1:]) + (
                len(ahead[cut + 1:]) - len(ahead[cut + 1:].lstrip())
            )
            parameters = [
                part for part in F._split_arguments(found.group(2)) if part.strip()
            ]
            if parameters == ["void"]:
                parameters = []
            one.parameters = found.group(2)
            conversion = bool(re.match(r"[A-Za-z_]", symbol)) and not symbol.startswith(
                ("new", "delete")
            )
            if conversion:
                one.kind = "conv"
                one.returns = symbol
            else:
                one.returns = returns
                if owner is not None:
                    if symbol in ("++", "--"):
                        one.kind = "postfix" if parameters else "unary"
                    else:
                        one.kind = "binary" if parameters else "unary"
                else:
                    one.kind = "binary" if len(parameters) > 1 else "unary"
            one.symbol = symbol
            one.end = found.end()
            one.body = None
            if found.group(4) == "{":
                try:
                    closing = F._matching(text, found.end() - 1)
                except ValueError:
                    closing = -1
                if closing > 0:
                    one.body = (found.end() - 1, closing)
            one.name = None
            one.throws = False
            one.own = False
            one.free = False
            if owner is None and len(parameters) == 1 and not conversion:
                # `Vec operator-(const Vec &a)`: one operand, which is the
                # object it is used on. It stays a function; found through
                # the class of what it takes.
                taken = re.sub(r"=.*$", "", parameters[0], flags=re.S)
                words = _strip(taken).replace("*", " * ").split()
                if words and words[0] in self.classes and "*" not in words:
                    one.owner = owner = words[0]
                    one.kind = "unary"
                    one.free = True
            self.operators.append(one)
            if len(parameters) == 2 and symbol != "()" and not conversion:
                self.between.setdefault(symbol, []).append(
                    tuple(_taken_as(part) for part in parameters)
                )
                if owner is not None:
                    continue  # a friend's, written inside the class
            if owner is not None:
                self.by_class.setdefault((owner, symbol, one.kind), []).append(one)

    def read_functions(self) -> None:
        F = self.F
        text = self.text
        for match, closing, name, returns in F._every_body(text):
            if name.startswith("operator"):
                continue
            owner = self.owner_of(match)
            spelled = F._result_spelling(returns)
            self.functions.setdefault((owner, name), []).append(
                (spelled, match.group(2), match.end() - 1, closing)
            )

    def every_base(self, name: str) -> "list[str]":
        """The class and every class it inherits from, nearest first."""

        found = [name]
        index = 0
        while index < len(found):
            for base in self.bases.get(found[index]) or ():
                base = base.strip()
                if base and base not in found:
                    found.append(base)
            index += 1
        return found

    def operator_of(self, owner: str, symbol: str, kind: str) -> "list[_Operator]":
        """The operators an object of `owner` is used with, its own or a base's."""

        for one in self.every_base(owner):
            held = self.by_class.get((one, symbol, kind))
            if held:
                return held
            if symbol == "=" and not self.assigned_as_its_base(one):
                # A class that writes none has one all the same, which
                # assigns each of its parts and hides its base's.
                return []
        return []

    def assigned_by_parts_that_throw(self, name: str, seen: "tuple[str, ...]" = ()) -> bool:
        """Whether the assignment C++ writes for a class can throw: a part's can."""

        if name in seen:
            return False
        parts = [one.strip() for one in self.bases.get(name) or ()] + [
            _strip(spelled) for _held, spelled in self.F._CLASS_MEMBERS.get(name, ())
            if "*" not in spelled and "&" not in spelled
        ]
        for part in parts:
            owner = self.class_of(part)
            if owner is None:
                continue
            own = [
                one for one in self.by_class.get((owner, "=", "binary")) or ()
                if self.class_of(_taken_as(one.parameters)) == owner
            ]
            if any(one.throws for one in own) or not own and self.assigned_by_parts_that_throw(
                owner, (*seen, name)
            ):
                return True
        return False

    def assigned_as_its_base(self, name: str) -> bool:
        """Whether a class says `using Base::operator=;`."""

        if name not in self.takes_its_bases:
            head = next(self.F._heads_of(self.text, name), None)
            body = ""
            if head is not None:
                opens = self.text.find("{", head.start())
                try:
                    body = self.text[opens: self.F._matching(self.text, opens)]
                except ValueError:
                    pass
            self.takes_its_bases[name] = bool(re.search(
                r"\busing\b[^;{}]*::\s*(?:operator\s*=(?!=)|op_assign\b)", body
            ))
        return self.takes_its_bases[name]

    def told_apart(self, found: "list[_Operator]", given: "str | None"):
        """The one of a class's operators that takes what is on its right.

        `seconds - milliseconds` is milliseconds and `seconds - seconds` is
        seconds: which of them answered is read off the operand. None where
        they answer different things and nothing says which was meant.
        """

        if len({one.returns for one in found}) <= 1:
            return found[0] if found else None
        held = self.class_of(given)
        for one in found:
            taken = _taken_as(one.parameters)
            if held is not None and self.class_of(taken) in self.every_base(held):
                return one
            if held is None and given and _strip(taken) == _strip(str(given)):
                return one
        if held is None and self.scalar(given):
            numbers = [one for one in found if self.scalar(_taken_as(one.parameters))]
            if len({one.returns for one in numbers}) == 1:
                return numbers[0]
        return None

    def methods_of(self, owner: "str | None", name: str):
        if owner is None:
            return self.functions.get((None, name), [])
        for one in self.every_base(owner):
            held = self.functions.get((one, name))
            if held:
                return held
        return []

    def taken_between(self, symbol: str, left, right) -> bool:
        """Whether an operator that is no member takes these two as they are."""

        def as_it_is(wanted: str, held) -> bool:
            owner = self.class_of(held)
            if owner is None:
                return held is None or self.class_of(wanted) is None
            return self.class_of(wanted) in self.every_base(owner)

        return any(
            as_it_is(first, left) and as_it_is(second, right)
            for first, second in self.between.get(symbol, ())
        )

    def declared_alone(self, name: str) -> "list[str]":
        """What a function this file only declares takes, form by form."""

        if name not in self.prototypes:
            self.prototypes[name] = [
                ", ".join(one)
                for one in self.F._parameter_lists(self.text, "", name)
            ]
        return self.prototypes[name]

    # -- which operators can throw ---------------------------------------

    def settle_throwing(self) -> None:
        """Mark each operator that can leave with an exception in flight.

        One whose own body throws; and one whose body is certain to reach
        something that does - a function or a method of its own class that
        it calls by name, or an operator already marked.
        """

        F = self.F
        text = self.text
        memo: "dict[tuple[str | None, str], bool]" = {}

        def body_throws(span, owner, trail) -> bool:
            body = F._without_literals(text[span[0]: span[1]])
            if F._THROW.search(body):
                return True
            # A use of an operator already named, which is one that throws.
            if _A_NAMED_CALL.search(body):
                return True
            # An object declared here, whose constructor may.
            for built in re.finditer(
                r"(?<![\w.>:~])([A-Za-z_]\w*)\s+[A-Za-z_]\w*\s*[;({=]", body
            ):
                if built.group(1) in self.classes and function_throws(
                    built.group(1), built.group(1), trail
                ):
                    return True
            for called in re.finditer(r"(?<![\w.>:~])([A-Za-z_]\w*)\s*\(", body):
                name = called.group(1)
                if name in F._NOT_A_TYPE or name in _STATEMENT_WORDS:
                    continue
                if name in F._BUILDS_THAT_THROW:
                    return True
                if owner is not None and self.methods_of(owner, name):
                    if function_throws(owner, name, trail):
                        return True
                elif function_throws(None, name, trail):
                    return True
                elif name in self.classes and function_throws(name, name, trail):
                    return True
            return False

        def function_throws(owner, name, trail) -> bool:
            key = (owner, name)
            if key in memo:
                return memo[key]
            if key in trail:
                return False
            answer = False
            for _result, _parameters, opening, closing in self.methods_of(owner, name):
                holder = owner
                if owner is not None:
                    holder = next(
                        (one for one in self.every_base(owner)
                         if self.functions.get((one, name))),
                        owner,
                    )
                if F._copies_a_thrower_in(_parameters) or body_throws(
                    (opening, closing), holder, trail | {key}
                ):
                    answer = True
                    break
            memo[key] = answer
            return answer

        for one in self.operators:
            if one.body is None:
                continue
            if F._THROW.search(F._without_literals(text[one.body[0]: one.body[1]])):
                one.throws = True
                one.own = True
            elif F._copies_a_thrower_in(", ".join(one.parameters)) or body_throws(
                one.body, None if one.free else one.owner, frozenset()
            ):
                one.throws = True

    def settle_every_other(self) -> None:
        """Mark the operators that cannot throw too, where a call will do.

        For a program the passes that read an operator by its operands' names
        turned away: here each operand is an expression with a type. Not `=`
        on the class's own object, which every pass knows as a copy, and not
        the star and the arrow a holder is read through.
        """

        for one in self.operators:
            if one.throws or one.kind == "conv" or one.owner not in self.classes:
                continue
            if one.symbol in ("->", "&", "*", "++", "--") and one.kind != "binary":
                continue
            if one.symbol in _FOLLOWED_ELSEWHERE or one.symbol in _NOT_NAMED:
                continue
            if one.symbol == "<<" or one.symbol not in _WORDS:
                continue
            if one.symbol == "=" and self.class_of(_taken_as(one.parameters)) == one.owner:
                continue
            one.throws = True

    def name_what_is_between(self) -> None:
        """`operator==(int, const M &)`: named, and used as the function it is.

        One whose left operand is no object is a method of nothing. Only for
        a program that is read a second time, as `settle_every_other` says.
        """

        for one in self.operators:
            if one.owner is not None or one.kind != "binary" or one.name:
                continue
            if one.symbol not in _WORDS or one.symbol in ("<<", ">>"):
                continue
            taken = [
                _taken_as(part) for part in self.F._split_arguments(one.parameters)
                if part.strip()
            ]
            if (
                len(taken) == 2
                and self.class_of(taken[0]) is None
                and self.class_of(taken[1]) is not None
            ):
                # Named for both operands: `double + complex<double>` and
                # `float + complex<float>` are two functions.
                between = re.sub(r"\W+", "_", f"{taken[0]}_{self.class_of(taken[1])}")
                one.name = f"{_PREFIX}{_WORDS[one.symbol]}__between_{between}"
                self.standing.setdefault(one.symbol, []).append((*taken, one))

    def choose_names(self) -> None:
        """Name every operator of a family one of which can throw.

        A family is the operators of one symbol in classes that inherit from
        one another: a call through a base reaches whichever of them the
        object has, so they are one name or none.
        """

        F = self.F

        def followed_here(one) -> bool:
            """Whether this is an operator this pass gives a name to."""

            return (
                one.owner is not None
                and one.owner in self.classes
                and one.symbol not in _FOLLOWED_ELSEWHERE
                and one.symbol not in _NOT_NAMED
                and not (one.symbol == "<<" and one.kind == "binary")
                and (one.kind == "conv" or one.symbol in _WORDS)
            )

        def related(one, other) -> bool:
            return (
                other.owner == one.owner
                or other.owner in self.every_base(one.owner)
                or one.owner in self.every_base(other.owner)
            )

        for one in self.operators:
            if not one.throws:
                continue
            if one.symbol in _FOLLOWED_ELSEWHERE:
                one.throws = False
                continue
            if followed_here(one):
                # A conversion happens wherever its object stands, and is
                # followed only where its own body throws: one that might,
                # through something it calls, is left as it always was.
                if one.kind == "conv" and not one.own:
                    one.throws = False
                continue
            one.throws = False
            if not one.own:
                continue  # as it always was: not followed, and not refused
            if one.owner is None or one.owner not in self.classes:
                raise F.CppTranslationError(
                    self.filename,
                    F._line_of(self.text, one.start),
                    f"operator{one.symbol} here can throw, and it is not a "
                    f"member of a class this file declares - its left operand "
                    f"is not an object of one. py2bin tests for an exception "
                    f"after each call that can raise one, and follows an "
                    f"operator only as a method of its class; give this one a "
                    f"name and call that",
                )
            if one.symbol == "<<" and one.kind == "binary":
                # Followed as a chain by the exception pass, one insertion
                # to a statement - where it is written as one.
                self.chained.add(one.owner)
                continue
            why = _NOT_NAMED.get(one.symbol, "it is not followed")
            raise F.CppTranslationError(
                self.filename,
                F._line_of(self.text, one.start),
                f"operator{one.symbol} of {one.owner} can throw. py2bin "
                f"tests for an exception after each call that can raise "
                f"one, and writes a use of an operator that throws as a "
                f"call of a method to do it - which this one cannot be: "
                f"{why}. Give it a name and call that",
            )
        # Families: every class that declares the same operator and is a
        # base of, or derives from, one that throws.
        changed = True
        while changed:
            changed = False
            for one in self.operators:
                if one.throws or not followed_here(one):
                    continue
                for other in self.operators:
                    if (
                        other.throws
                        and other is not one
                        and (other.symbol, other.kind) == (one.symbol, one.kind)
                        and related(one, other)
                    ):
                        one.throws = True
                        changed = True
                        break
        for one in self.operators:
            if not one.throws:
                continue
            if one.own:
                self.strict = True
            family = sorted(
                other.owner
                for other in self.operators
                if other.throws
                and (other.symbol, other.kind) == (one.symbol, one.kind)
                and related(one, other)
            )
            root = family[0] if family else one.owner
            if one.kind == "conv":
                one.name = f"{_CONVERSION}{_mangled(one.symbol)}__{root}"
            elif one.kind == "unary" and one.symbol in _UNARY_WORDS:
                one.name = f"{_PREFIX}{_UNARY_WORDS[one.symbol]}__{root}"
            elif one.kind == "postfix":
                one.name = f"{_PREFIX}{_WORDS[one.symbol]}_post__{root}"
            else:
                one.name = f"{_PREFIX}{_WORDS[one.symbol]}__{root}"
            if one.free:
                one.name += "__free"
                self.free.add(one.name)
            self.named.add(one.name)

    # -- reading types ---------------------------------------------------

    def class_of(self, typed: "str | None") -> "str | None":
        """The class a type names an object of, or None for anything else."""

        if not typed or "*" in typed:
            return None
        bare = _strip(str(typed))
        return bare if bare in self.classes else None

    def scalar(self, typed: "str | None") -> bool:
        """Whether a type is known and is not an object of a class."""

        if not typed:
            return False
        if "*" in typed:
            return True
        bare = _strip(str(typed))
        if bare in self.classes:
            return False
        words = bare.split()
        return bool(words) and (
            all(word in _FUNDAMENTAL for word in words)
            or bare in self.F._TYPEDEF_NAMES
            or bare in set((self.F._ENUMERATORS or {}).values())
            or bare in ("size_t", "ssize_t", "ptrdiff_t", "nullptr_t")
        )


class _Body:
    """One function's body: its statements parsed, its operator uses written."""

    def __init__(
        self, unit: _Unit, lo: int, hi: int, owner, returns: str, parameters: str = ""
    ) -> None:
        self.unit = unit
        self.F = unit.F
        self.text = unit.text
        self.lo = lo
        self.hi = hi
        self.owner = owner
        self.returns = returns
        self.tokens = [
            (found.lastgroup, found.group(), found.start() + lo, found.end() + lo)
            for found in _TOKEN.finditer(unit.text[lo:hi])
            if found.lastgroup != "space"
        ]
        self.at = 0
        self.edits: "list[tuple[int, int, str]]" = []
        self.trees: "list[_Node]" = []
        #: What this function declares, as (name, type, where): its
        #: parameters, then each local in the order it is written.
        self.locals: "list[tuple[str, str, int]]" = []
        for name, held in self.F._declared_parameters(parameters).items():
            self.locals.append((name, held, lo - 1))

    # -- tokens ----------------------------------------------------------

    def peek(self, ahead: int = 0):
        index = self.at + ahead
        if index < len(self.tokens):
            return self.tokens[index]
        return ("end", "", self.hi, self.hi)

    def text_of(self, ahead: int = 0) -> str:
        return self.peek(ahead)[1]

    def take(self):
        token = self.peek()
        self.at += 1
        return token

    def closing(self, index: int) -> int:
        """The index of the token closing the bracket at token `index`."""

        pairs = {"(": ")", "[": "]", "{": "}"}
        depth = 0
        for at in range(index, len(self.tokens)):
            piece = self.tokens[at][1]
            if self.tokens[at][0] != "punct":
                continue
            if piece in pairs:
                depth += 1
            elif piece in (")", "]", "}"):
                depth -= 1
                if depth == 0:
                    return at
        return len(self.tokens)

    # -- statements ------------------------------------------------------

    def block(self, stop: int) -> None:
        """The statements up to token index `stop`."""

        while self.at < stop:
            self.statement(stop)

    def statement(self, stop: int) -> None:
        kind, piece, start, _end = self.peek()
        if kind == "punct" and piece == "{":
            close = self.closing(self.at)
            self.at += 1
            self.block(min(close, stop))
            self.at = min(close, stop) + 1
            return
        if kind == "punct" and piece in (";", "}"):
            self.at += 1
            return
        if kind == "mark":
            self.at += 1
            return
        if kind == "id":
            if piece in ("case",):
                self.skip_to((":",), stop)
                return
            if piece in ("default", "public", "private", "protected") and self.text_of(1) == ":":
                self.at += 2
                return
            if self.text_of(1) == ":" and piece not in _STATEMENT_WORDS and self.text_of(2) != ":":
                self.at += 2
                return
            if piece in ("else", "do", "try"):
                self.at += 1
                return
            if piece in ("break", "continue", "goto", "typedef", "using", "static_assert"):
                self.skip_to((";",), stop)
                return
            if piece in ("struct", "class", "union", "enum") and self.declares_a_type():
                self.skip_to((";",), stop)
                return
            if piece == "catch":
                self.at += 1
                if self.text_of() == "(":
                    self.at = self.closing(self.at) + 1
                return
            if piece in ("if", "while", "switch") and self.text_of(1) == "(":
                self.at += 1
                close = self.closing(self.at)
                self.at += 1
                wants = (
                    ("scalar" if self.unit.lenient else None)
                    if piece == "switch" else "bool"
                )
                self.heading(close, wants)
                self.at = close + 1
                return
            if piece == "for" and self.text_of(1) == "(":
                self.at += 1
                close = self.closing(self.at)
                self.at += 1
                parts = self.split_at(self.at, close, ";")
                if len(parts) == 1:
                    colon = self.split_at(self.at, close, ":")
                    if len(colon) == 2:
                        head = self.tokens[colon[0][0]: colon[0][1]]
                        if head and head[-1][0] == "id":
                            spelled = " ".join(
                                piece for _kind, piece, _s, _e in head[:-1] if piece != "&&"
                            )
                            self.locals.append((head[-1][1], spelled, head[-1][2]))
                        self.at = colon[1][0]
                        self.expression_until(close, wants="")
                else:
                    for index, (begin, finish) in enumerate(parts):
                        self.at = begin
                        if begin >= finish:
                            continue
                        if index == 0:
                            self.simple(finish)
                        else:
                            self.expression_until(
                                finish, wants="bool" if index == 1 else ""
                            )
                self.at = close + 1
                return
            if piece in ("return", "co_return"):
                self.at += 1
                finish = self.find((";",), stop)
                if self.at < finish:
                    # A chain of insertions handed back is one the exception
                    # pass cuts as it does a statement's: whoever called
                    # this tests after it.
                    self.expression_until(finish, wants=self.returned(), own=True)
                self.at = finish + 1
                return
            if piece == "throw":
                self.at += 1
                finish = self.find((";",), stop)
                if self.at < finish:
                    self.expression_until(finish, wants="")
                self.at = finish + 1
                return
        finish = self.find((";",), stop)
        self.simple(finish, own=True)
        self.at = finish + 1

    def returned(self) -> "str | None":
        spelled = self.returns.strip()
        if not spelled:
            return None
        if _strip(spelled) in self.unit.classes and "*" not in spelled:
            return _strip(spelled)
        return spelled

    def declares_a_type(self) -> bool:
        """`struct P { ... };` or `struct P;` rather than `struct P p = ...`."""

        index = self.at + 1
        if self.tokens[index][0] == "id" if index < len(self.tokens) else False:
            index += 1
        return index < len(self.tokens) and self.tokens[index][1] in ("{", ";", ":")

    def find(self, marks, stop: int) -> int:
        """The token index of the first of `marks` outside every bracket."""

        depth = 0
        for at in range(self.at, stop):
            if self.tokens[at][0] != "punct":
                continue
            piece = self.tokens[at][1]
            if depth == 0 and piece in marks:
                return at
            if piece in "([{":
                depth += 1
            elif piece in ")]}":
                depth -= 1
                if depth < 0:
                    return at
        return stop

    def skip_to(self, marks, stop: int) -> None:
        self.at = self.find(marks, stop) + 1

    def split_at(self, begin: int, finish: int, mark: str):
        parts = []
        depth = 0
        start = begin
        for at in range(begin, finish):
            if self.tokens[at][0] != "punct":
                continue
            piece = self.tokens[at][1]
            if piece in "([{":
                depth += 1
            elif piece in ")]}":
                depth -= 1
            elif piece == mark and depth == 0:
                parts.append((start, at))
                start = at + 1
        parts.append((start, finish))
        return parts

    def heading(self, close: int, wants) -> None:
        """What an `if`, a `while` or a `switch` is asked: an expression, or a
        declaration whose value is."""

        declared = self.declaration_at(close)
        if declared is not None:
            self.declaration(declared, close)
            return
        self.expression_until(close, wants=wants)

    def simple(self, finish: int, own: bool = False) -> None:
        """A declaration or an expression, up to token index `finish`.

        `own` where it is a statement of its own rather than a part of a
        loop's head.
        """

        if self.at >= finish:
            return
        declared = self.declaration_at(finish)
        if declared is not None:
            self.declaration(declared, finish)
            return
        self.expression_until(finish, wants="", own=own)

    # -- declarations ----------------------------------------------------

    def is_a_type(self, name: str) -> bool:
        F = self.F
        return (
            name in self.unit.classes
            or name in F._TYPEDEF_NAMES
            or name in _SPECIFIERS
            or name in set((F._ENUMERATORS or {}).values())
        )

    def declaration_at(self, finish: int):
        """Where the declarators begin if what starts here declares something.

        Answered as (the type's spelling, the token index after it).
        """

        index = self.at
        words: "list[str]" = []
        typed = False
        while index < finish and self.tokens[index][0] == "id" and (
            self.tokens[index][1] in _SPECIFIERS
        ):
            if self.tokens[index][1] in _FUNDAMENTAL or self.tokens[index][1] == "auto":
                typed = True
            words.append(self.tokens[index][1])
            index += 1
        if not typed:
            if index >= finish or self.tokens[index][0] != "id":
                return None
            name = self.tokens[index][1]
            if name in _STATEMENT_WORDS or name in _CASTS:
                return None
            spelled = name
            index += 1
            while (
                index + 1 < finish
                and self.tokens[index][1] == "::"
                and self.tokens[index + 1][0] == "id"
            ):
                spelled += "::" + self.tokens[index + 1][1]
                index += 2
            after = index
            stars = 0
            while after < finish and (
                self.tokens[after][1] in ("*", "&", "&&")
                or self.tokens[after][1] in ("const", "volatile")
            ):
                if self.tokens[after][1] in ("*", "&", "&&"):
                    stars += 1
                after += 1
            if after >= finish or self.tokens[after][0] != "id":
                return None
            if self.tokens[after][1] in _STATEMENT_WORDS:
                return None
            # `a * b;` multiplies unless `a` is a type: two names side by
            # side can only declare, and with a `*` between them it is the
            # first name that says.
            if stars and not self.is_a_type(name.split("::")[-1]):
                return None
            follows = self.tokens[after + 1][1] if after + 1 < finish else ";"
            if follows not in ("=", ";", "(", "{", "[", ",", ":"):
                return None
            words.append(spelled)
            return (" ".join(words), index)
        while index < finish and self.tokens[index][0] == "id" and (
            self.tokens[index][1] in ("const", "volatile")
        ):
            index += 1
        after = index
        while after < finish and (
            self.tokens[after][1] in ("*", "&", "&&", "const", "volatile")
        ):
            after += 1
        if after >= finish or self.tokens[after][0] != "id":
            return None
        if self.tokens[after][1] in _STATEMENT_WORDS:
            return None
        return (" ".join(words), index)

    def declaration(self, declared, finish: int) -> None:
        spelled, index = declared
        self.at = index
        for begin, end in self.split_at(index, finish, ","):
            at = begin
            stars = ""
            while at < end and self.tokens[at][1] in ("*", "&", "&&", "const", "volatile"):
                if self.tokens[at][1] == "*":
                    stars += "*"
                at += 1
            if at >= end or self.tokens[at][0] != "id":
                continue
            declared_name, declared_at = self.tokens[at][1], self.tokens[at][2]
            at += 1
            dimensions = ""
            while at < end and self.tokens[at][1] == "[":
                at = self.closing(at) + 1
                dimensions += "*"
            held = (spelled + " " + stars).strip()
            self.locals.append((declared_name, (held + " " + dimensions).strip(), declared_at))
            if at >= end:
                continue
            taken = _strip(held) if self.unit.class_of(held) else held
            piece = self.tokens[at][1]
            if piece == "=":
                self.at = at + 1
                if self.text_of() == "{" and self.unit.lenient:
                    # `int t[2] = {n, m};`: each is taken as an element is.
                    close = self.closing(at + 1)
                    element = held.replace("*", " ").strip() if dimensions else held
                    if self.unit.scalar(element):
                        for one_begin, one_end in self.split_at(at + 2, close, ","):
                            self.at = one_begin
                            if one_begin < one_end and self.text_of() != "{":
                                self.expression_until(one_end, wants=element)
                elif self.text_of() == "{":
                    self.at = at + 1
                    self.expression_until(end, wants=None)
                else:
                    self.expression_until(end, wants=taken)
            elif piece in ("(", "{"):
                close = self.closing(at)
                parts = [one for one in self.split_at(at + 1, close, ",") if one[0] < one[1]]
                for one_begin, one_end in parts:
                    self.at = one_begin
                    if self.unit.class_of(held):
                        wants = ("ctor", _strip(held), parts.index((one_begin, one_end)), len(parts))
                    else:
                        wants = taken if len(parts) == 1 else None
                    self.expression_until(one_end, wants=wants)
            elif piece == ":":
                self.at = at + 1
                self.expression_until(end, wants="")
        self.at = finish

    # -- expressions -----------------------------------------------------

    def expression_until(self, finish: int, wants, own: bool = False) -> None:
        """Parse the tokens up to `finish` as one expression and keep its tree."""

        if self.at >= finish:
            return
        saved = self.tokens
        begun = self.at
        self.tokens = saved[:finish]
        try:
            try:
                tree = self.comma()
                read = self.at >= finish
            except (_Unread, IndexError):
                read = False
            if not read:
                # Not an expression this reads. Left as it stands - unless
                # it could hold an object whose operator throws, which
                # would then go by unseen.
                begin, end = saved[begun][2], saved[finish - 1][3]
                if self.unit.strict and self.unit.suspects.search(
                    self.F._without_literals(self.text[begin:end])
                ):
                    raise _Refused(
                        begin,
                        f"py2bin cannot read "
                        f"`{' '.join(self.text[begin:end].split())[:120]}` as an "
                        f"expression, and an operator of this file can throw. "
                        f"py2bin writes a use of an operator that throws as a "
                        f"call it can test after, and has to read the "
                        f"expression to find one; write this more simply, a "
                        f"step to a line",
                    )
                return
            tree.wants = wants
            tree.own = own
            self.trees.append(tree)
        finally:
            self.tokens = saved
            self.at = finish

    def comma(self) -> _Node:
        left = self.assignment()
        while self.text_of() == "," and self.peek()[0] == "punct":
            self.take()
            right = self.assignment()
            left = _Node("comma", left.start, right.end, [left, right])
        return left

    def assignment(self) -> _Node:
        left = self.conditional()
        kind, piece, _start, _end = self.peek()
        if kind == "punct" and piece in _ASSIGNMENTS:
            self.take()
            if self.text_of() == "{" and self.peek()[0] == "punct":
                right = self.braces()
            else:
                right = self.assignment()
            return _Node("assign", left.start, right.end, [left, right], symbol=piece)
        return left

    def conditional(self) -> _Node:
        asked = self.binary(len(_BINARY_LEVELS) - 1)
        if self.text_of() == "?" and self.peek()[0] == "punct":
            self.take()
            first = self.comma()
            if self.text_of() != ":":
                raise _Unread()
            self.take()
            second = self.assignment()
            return _Node("choice", asked.start, second.end, [asked, first, second])
        return asked

    def binary(self, level: int) -> _Node:
        if level < 0:
            return self.unary()
        left = self.binary(level - 1)
        while True:
            kind, piece, _start, _end = self.peek()
            if kind != "punct" or piece not in _BINARY_LEVELS[level]:
                return left
            self.take()
            right = self.binary(level - 1)
            left = _Node("binary", left.start, right.end, [left, right], symbol=piece)

    def unary(self) -> _Node:
        kind, piece, start, _end = self.peek()
        if kind == "punct" and piece in ("-", "+", "!", "~", "*", "&", "++", "--"):
            self.take()
            operand = self.unary()
            return _Node("unary", start, operand.end, [operand], symbol=piece)
        if kind == "punct" and piece == "&&":
            raise _Unread()
        if kind == "id" and piece == "sizeof":
            self.take()
            if self.text_of() == "(":
                close = self.closing(self.at)
                end = self.tokens[close][3] if close < len(self.tokens) else self.hi
                self.at = close + 1
                node = _Node("opaque", start, end)
                node.typed = "unsigned " + self.F._as_wide_as_a_pointer()
                node.asked = True
                return self.postfix(node)
            operand = self.unary()
            node = _Node("opaque", start, operand.end)
            node.typed = "unsigned " + self.F._as_wide_as_a_pointer()
            node.asked = True
            return node
        if kind == "id" and piece in ("new", "delete", "throw", "co_await"):
            self.take()
            if piece == "delete" and self.text_of() == "[":
                self.take()
                if self.text_of() != "]":
                    raise _Unread()
                self.take()
            if piece == "new":
                # `new T(args)` and `new T[n]`: the type, then what builds it.
                room = []
                if self.text_of() == "(":
                    # `new (room) T(args)`, built where it is told to be.
                    room = self.arguments(self.closing(self.at))
                    if self.peek()[0] != "id":
                        raise _Unread()
                words = []
                while self.peek()[0] == "id" or self.text_of() in ("::", "*"):
                    words.append(self.take()[1])
                kids = []
                end = self.tokens[self.at - 1][3]
                if self.text_of() in ("(", "{") and self.peek()[0] == "punct":
                    close = self.closing(self.at)
                    kids = self.arguments(close)
                    end = self.tokens[close][3]
                elif self.text_of() == "[":
                    close = self.closing(self.at)
                    self.take()
                    inner = self.comma()
                    if self.at != close:
                        raise _Unread()
                    self.take()
                    kids = [inner]
                    end = self.tokens[close][3]
                kids = [*room, *kids]
                node = _Node("new", start, end, kids, name=" ".join(words))
                for kid in kids:
                    kid.wants = None
                return node
            operand = self.unary()
            return _Node("keyword", start, operand.end, [operand], symbol=piece)
        if kind == "punct" and piece == "(" and self.a_cast():
            close = self.closing(self.at)
            spelled = " ".join(
                self.tokens[index][1] for index in range(self.at + 1, close)
            )
            self.at = close + 1
            operand = self.unary()
            node = _Node("cast", start, operand.end, [operand], name=spelled)
            return node
        return self.postfix(self.primary())

    def a_cast(self) -> bool:
        """Whether the `(` here opens `(type)` in front of what it converts."""

        close = self.closing(self.at)
        if close >= len(self.tokens) or close == self.at + 1:
            return False
        inside = self.tokens[self.at + 1: close]
        words = [piece for kind, piece, _s, _e in inside if kind == "id"]
        if not words or any(
            kind not in ("id", "punct") or (kind == "punct" and piece not in ("*", "&", "::"))
            for kind, piece, _s, _e in inside
        ):
            return False
        names = [word for word in words if word not in _SPECIFIERS]
        if len(names) > 1 and "::" not in [piece for _k, piece, _s, _e in inside]:
            return False
        if names and not self.is_a_type(names[-1]):
            return False
        if not names and not any(word in _FUNDAMENTAL for word in words):
            return False
        after = self.tokens[close + 1] if close + 1 < len(self.tokens) else None
        if after is None:
            return False
        if after[0] in ("id", "num", "str", "chr"):
            return after[1] not in ("const", "volatile")
        return after[1] in ("(", "-", "+", "!", "~", "*", "&", "++", "--")

    def primary(self) -> _Node:
        kind, piece, start, end = self.peek()
        if kind in ("num", "str", "chr"):
            self.take()
            # Adjacent string literals are one.
            while kind == "str" and self.peek()[0] == "str":
                end = self.take()[3]
            return _Node("literal", start, end)
        if kind == "punct" and piece == "(":
            close = self.closing(self.at)
            if close >= len(self.tokens):
                raise _Unread()
            self.take()
            inner = self.comma()
            if self.at != close:
                raise _Unread()
            self.take()
            return _Node("paren", start, self.tokens[close][3], [inner])
        if kind == "punct" and piece == "{":
            return self.braces()
        if kind == "punct" and piece == "[":
            # A lambda that is still written as one: nothing here reads it.
            raise _Unread()
        if kind == "punct" and piece == "::" and self.peek(1)[0] == "id":
            self.take()
            kind, piece, _start, end = self.peek()
        if kind != "id":
            raise _Unread()
        if piece in _CASTS:
            self.take()
            if self.text_of() != "<":
                raise _Unread()
            depth = 0
            begin = self.at
            while self.at < len(self.tokens):
                one = self.take()[1]
                if one == "<":
                    depth += 1
                elif one == ">":
                    depth -= 1
                    if depth == 0:
                        break
                elif one == ">>":
                    depth -= 2
                    if depth <= 0:
                        break
            spelled = " ".join(
                self.tokens[index][1] for index in range(begin + 1, self.at - 1)
            )
            if self.text_of() != "(":
                raise _Unread()
            close = self.closing(self.at)
            self.take()
            inner = self.comma()
            if self.at != close:
                raise _Unread()
            self.take()
            return _Node("cast", start, self.tokens[close][3], [inner], name=spelled)
        if piece in ("return", "else", "do", "case", "goto", "operator", "if", "while", "for", "switch"):
            raise _Unread()
        self.take()
        name = piece
        while self.text_of() == "::" and self.peek(1)[0] == "id":
            self.take()
            last = self.take()
            name += "::" + last[1]
            end = last[3]
        # Words of a type written where a value goes: `unsigned(x)`, `long
        # long(x)`.
        if name in _FUNDAMENTAL:
            while self.peek()[0] == "id" and self.text_of() in _FUNDAMENTAL:
                last = self.take()
                name += " " + last[1]
                end = last[3]
        return _Node("name", start, end, name=name)

    def braces(self) -> _Node:
        start = self.peek()[2]
        close = self.closing(self.at)
        if close >= len(self.tokens):
            raise _Unread()
        kids = self.arguments(close)
        node = _Node("list", start, self.tokens[close][3], kids)
        for kid in kids:
            kid.wants = None
        return node

    def arguments(self, close: int) -> "list[_Node]":
        """Each expression between the bracket at the cursor and `close`."""

        self.take()
        kids = []
        while self.at < close:
            if self.text_of() == "{" and self.peek()[0] == "punct":
                kids.append(self.braces())
            else:
                kids.append(self.assignment())
            if self.at < close:
                if self.text_of() != ",":
                    raise _Unread()
                self.take()
        if self.at != close:
            raise _Unread()
        self.take()
        return kids

    def postfix(self, node: _Node) -> _Node:
        while True:
            kind, piece, _start, end = self.peek()
            if kind != "punct":
                return node
            if piece in (".", "->"):
                self.take()
                if self.text_of() == "~":
                    self.take()
                named = self.take()
                if named[0] != "id":
                    raise _Unread()
                if named[1] == "operator":
                    raise _Unread()
                node = _Node(
                    "member", node.start, named[3], [node], symbol=piece, name=named[1]
                )
            elif piece == "(":
                close = self.closing(self.at)
                if close >= len(self.tokens):
                    raise _Unread()
                kids = self.arguments(close)
                node = _Node("call", node.start, self.tokens[close][3], [node, *kids])
            elif piece == "[":
                close = self.closing(self.at)
                if close >= len(self.tokens):
                    raise _Unread()
                self.take()
                if self.at == close:
                    raise _Unread()
                inner = self.comma()
                if self.at != close:
                    raise _Unread()
                self.take()
                node = _Node("index", node.start, self.tokens[close][3], [node, inner])
            elif piece == "{" and node.kind == "name" and self.is_a_type(
                node.name.split("::")[-1]
            ):
                close = self.closing(self.at)
                kids = self.arguments(close)
                node = _Node("call", node.start, self.tokens[close][3], [node, *kids])
            elif piece in ("++", "--"):
                self.take()
                node = _Node("postfix", node.start, end, [node], symbol=piece)
            else:
                return node

    # -- types -----------------------------------------------------------

    def source(self, node: _Node) -> str:
        return self.text[node.start: node.end]

    def type_of(self, node: _Node) -> "str | None":
        if node.asked:
            return node.typed
        node.asked = True
        try:
            node.typed = self.read_type(node)
        except RecursionError:
            node.typed = None
        return node.typed

    def member_type(self, owner: str, name: str) -> "str | None":
        F = self.F
        for one in self.unit.every_base(owner):
            for held, spelled in F._CLASS_MEMBERS.get(one, ()):
                if held == name:
                    return spelled
        return None

    def as_a_number(self, typed: "str | None") -> "str | None":
        """What an object is once it stands beside a number, if it can be one."""

        owner = self.unit.class_of(typed)
        if owner is None or not self.unit.lenient:
            return None
        every = {
            one.symbol for one in self.unit.every_conversion_of(owner)
            if not one.explicit and self.unit.scalar(one.symbol)
        }
        return next(iter(every)) if len(every) == 1 else None

    def results(self, owner: "str | None", name: str) -> "str | None":
        answered = {result for result, *_rest in self.unit.methods_of(owner, name)}
        if len(answered) == 1:
            return next(iter(answered))
        return None

    def read_type(self, node: _Node) -> "str | None":
        F = self.F
        unit = self.unit
        kind = node.kind
        if kind == "literal":
            found = F._deduced_type(self.source(node), self.text, node.start)
            return str(found) if found is not None else "int"
        if kind == "paren":
            return self.type_of(node.kids[0])
        if kind == "opaque":
            return node.typed
        if kind == "name":
            name = node.name
            if name == "this":
                return f"{self.owner} *" if self.owner else None
            if name in ("true", "false"):
                return "bool"
            if name == "nullptr":
                return "void *"
            if "::" in name:
                found = F._deduced_type(name, self.text, node.start)
                return str(found) if found is not None else None
            # What this function declares, nearest above; then a member of
            # its class; then what the file declares outside every body.
            # Asked of the whole unit instead, a name is whatever the
            # nearest declaration of that spelling is - another function's
            # local as readily as this one's.
            for held_name, held, where in reversed(self.locals):
                if held_name == name and where < node.start:
                    if re.search(r"\bauto\b", held):
                        break
                    return held
            if self.owner is not None:
                member = self.member_type(self.owner, name)
                if member is not None:
                    return member
            found = F._deduced_type(name, unit.level(), -1)
            if found is not None:
                return str(found)
            found = F._deduced_type(name, self.text, node.start)
            if found is None:
                return None
            if unit.class_of(str(found)) is None and self.could_be(node):
                # Read off some other declaration of the name, which says
                # it is no object - and one somewhere says it is.
                return None
            return str(found)
        if kind == "member":
            held = self.type_of(node.kids[0])
            if held is None:
                return None
            spelled = str(held)
            if node.symbol == "->":
                if "*" in spelled:
                    spelled = spelled.rstrip().rstrip("*").strip()
                else:
                    owner = unit.class_of(spelled)
                    arrows = unit.operator_of(owner, "->", "unary") if owner else []
                    if not arrows:
                        return None
                    spelled = arrows[0].returns.rstrip().rstrip("*").strip()
            owner = unit.class_of(spelled)
            if owner is None:
                return None
            return self.member_type(owner, node.name)
        if kind == "call":
            callee = node.kids[0]
            while callee.kind == "paren":  # `(*this)(i, j)`
                callee = callee.kids[0]
            if callee.kind == "name":
                name = callee.name.split("::")[-1]
                if name in unit.classes:
                    return name
                if name in _FUNDAMENTAL or all(
                    word in _FUNDAMENTAL for word in callee.name.split()
                ):
                    return callee.name
                if self.owner is not None and "::" not in callee.name:
                    answered = self.results(self.owner, name)
                    if answered is not None:
                        return answered
                    if unit.methods_of(self.owner, name):
                        return None
                if unit.methods_of(None, name):
                    return self.results(None, name)
                # An object called: what its call operator answers.
                held = self.type_of(callee)
                owner = unit.class_of(held)
                if owner is not None:
                    calls = unit.operator_of(owner, "()", "binary") or unit.operator_of(
                        owner, "()", "unary"
                    )
                    answered = {one.returns for one in calls}
                    if len(answered) > 1:
                        # `T &operator()(i, j)` and the `const` one beside
                        # it answer one type.
                        answered = {
                            " ".join(re.sub(r"\bconst\b|&", " ", one).split())
                            for one in answered
                        }
                    if len(answered) == 1:
                        return next(iter(answered))
                    return None
                found = F._deduced_type(self.source(node), self.text, node.start)
                if found is not None:
                    return str(found)
                # A function nothing here defines: what a class of this
                # unit is answered by is defined in this unit, so this
                # answers a number or a pointer.
                if held is None and not self.could_be(callee):
                    return self.F._as_wide_as_a_pointer()
                return None
            if callee.kind == "member":
                held = self.type_of(callee.kids[0])
                if held is None:
                    return None
                spelled = str(held)
                if callee.symbol == "->":
                    if "*" in spelled:
                        spelled = spelled.rstrip().rstrip("*").strip()
                    else:
                        owner = unit.class_of(spelled)
                        arrows = unit.operator_of(owner, "->", "unary") if owner else []
                        if not arrows:
                            return None
                        spelled = arrows[0].returns.rstrip().rstrip("*").strip()
                owner = unit.class_of(spelled)
                if owner is None:
                    return None
                for one in unit.operators:
                    if one.name == callee.name:
                        return one.returns
                return self.results(owner, callee.name)
            return None
        if kind == "index":
            held = self.type_of(node.kids[0])
            if held is None:
                return None
            spelled = str(held)
            if "*" in spelled:
                # One star for one subscript: an array of pointers indexed is
                # a pointer, and not what it points at.
                return re.sub(r"\*\s*$", "", spelled).strip() or None
            owner = unit.class_of(spelled)
            if owner is None:
                return None
            answered = {
                one.returns
                for one in unit.operator_of(owner, "[]", "binary")
            }
            if len(answered) == 1:
                return next(iter(answered))
            return None
        if kind == "cast":
            return node.name
        if kind == "new":
            return node.name.rstrip() + " *"
        if kind == "postfix":
            held = self.type_of(node.kids[0])
            owner = unit.class_of(held)
            if owner is not None:
                found = unit.operator_of(owner, node.symbol, "postfix")
                return found[0].returns if found else None
            return held
        if kind == "unary":
            held = self.type_of(node.kids[0])
            if held is None:
                return None
            spelled = str(held)
            owner = unit.class_of(spelled)
            if owner is not None:
                if node.symbol == "&":
                    found = unit.operator_of(owner, "&", "unary")
                    return found[0].returns if found else spelled + " *"
                found = unit.operator_of(owner, node.symbol, "unary")
                if found:
                    return found[0].returns
                if node.symbol == "!":
                    return "bool"
                spelled = self.as_a_number(spelled)
                if spelled is None:
                    return None
            if node.symbol == "*":
                if "*" in spelled:
                    return re.sub(r"\*\s*$", "", spelled).strip() or None
                return None
            if node.symbol == "&":
                return spelled + " *"
            if node.symbol == "!":
                return "bool"
            return spelled
        if kind == "binary":
            left = self.type_of(node.kids[0])
            owner = unit.class_of(left)
            if owner is not None:
                found = unit.operator_of(owner, node.symbol, "binary")
                if found:
                    chosen = unit.told_apart(found, self.type_of(node.kids[1]))
                    return chosen.returns if chosen is not None else None
                if node.symbol == "!=" and unit.operator_of(owner, "==", "binary"):
                    return "bool"
                left = self.as_a_number(left)
            if left is None:
                return None
            right = self.type_of(node.kids[1])
            if unit.class_of(right) is not None:
                right = self.as_a_number(right)
            if right is None:
                return None
            if node.symbol in ("<", ">", "<=", ">=", "==", "!=", "&&", "||"):
                return "bool"
            if "*" in str(left):
                return self.F._as_wide_as_a_pointer() if "*" in str(right) else str(left)
            if "*" in str(right):
                return str(right)
            for wide in ("double", "float"):
                for one in (left, right):
                    if wide in str(one).split():
                        return str(one)
            return str(left)
        if kind == "assign":
            return self.type_of(node.kids[0])
        if kind == "comma":
            return self.type_of(node.kids[-1])
        if kind == "choice":
            first = self.type_of(node.kids[1])
            return first if first is not None else self.type_of(node.kids[2])
        return None

    # -- rewriting -------------------------------------------------------

    def receiver(self, node: _Node) -> str:
        """A node's text where a `.` is written after it."""

        written = self.emit(node)
        if node.written is not None or node.kind in (
            "name", "call", "member", "index", "paren", "literal"
        ):
            return written
        return f"({written})"

    def reached(self, node: _Node) -> str:
        """The same with the `.` - or, on `*p`, `p->`, which every pass reads."""

        inner = node
        while inner.kind == "paren":
            inner = inner.kids[0]
        if (
            self.unit.rereading
            and inner.kind == "unary"
            and inner.symbol == "*"
            and inner.written is None
            and self.goes_through_an_arrow(inner.kids[0])
        ):
            return f"{self.receiver(inner.kids[0])}->"
        return f"{self.receiver(node)}."

    def goes_through_an_arrow(self, node: _Node) -> bool:
        """Whether `node->m` is `(*node).m`: a pointer, or a library's holder."""

        held = self.type_of(node)
        if held is None:
            return False
        if "*" in str(held):
            return True
        owner = self.unit.class_of(held)
        return (
            owner is not None
            and (
                owner.startswith("__")
                or owner.partition("__")[0] in self.F._classes_shipped()
            )
            and bool(self.unit.operator_of(owner, "->", "unary"))
        )

    def place_of(self, node: _Node) -> bool:
        """Whether this names an object that stays where it is."""

        while node.kind == "paren":
            node = node.kids[0]
        return node.kind in ("name", "index") or (
            node.kind == "member" or node.kind == "unary" and node.symbol == "*"
        )

    def first_bases(self, name: str) -> "list[str]":
        """The bases whose object starts where the class's own does."""

        found: "list[str]" = []
        while name in self.unit.classes and self.unit.bases.get(name):
            name = self.unit.bases[name][0].strip()
            if name in found or name not in self.unit.classes:
                break
            found.append(name)
        return found

    def build_what_is_handed(self, node: _Node) -> None:
        """`v.push_back(text)` into a vector of `X`: `v.push_back(X(text))`.

        Where every form of what is called takes an object of one class in
        that place, and what is handed is of another that is no kind of it.
        C++ builds the object from it, and there it is written out.
        """

        unit = self.unit
        callee = node.kids[0]
        if callee.kind == "member":
            held = str(self.type_of(callee.kids[0]) or "")
            if callee.symbol == "->":
                if "*" not in held:
                    return
                held = held.rstrip().rstrip("*")
            owner = unit.class_of(held)
            if owner is None:
                return
        elif callee.kind == "name":
            owner = None
        else:
            return
        count = len(node.kids) - 1
        forms = [
            [part for part in self.F._split_arguments(parameters) if part.strip()]
            for _result, parameters, *_rest in unit.methods_of(owner, callee.name)
        ]
        forms = [one for one in forms if len(one) == count]
        if not forms:
            return
        for index, argument in enumerate(node.kids[1:]):
            taken = {_taken_as(one[index]) for one in forms}
            if len(taken) != 1:
                continue
            wanted = unit.class_of(next(iter(taken)))
            given = self.type_of(argument)
            if wanted is None or "*" in next(iter(taken)) or given is None:
                continue
            handed = unit.class_of(given)
            built_from = [
                _taken_as(parameters)
                for _result, parameters, *_rest in unit.methods_of(wanted, wanted)
            ]
            spelled = self.emit(argument)
            if handed is None:
                # A string as C writes it, where one of the forms takes a
                # `string` and none takes it as it is.
                if not re.fullmatch(r"(?:const\s+)?char\s*(?:const\s*)?(?:\*|\[\w*\])", given.strip()):
                    continue
                if any("char" in one and "*" in one for one in built_from):
                    continue
                handed = "string"
                spelled = f"string({spelled})"
            if wanted == handed or wanted in unit.every_base(handed):
                continue
            if not any(
                "*" not in one and unit.class_of(one) == handed for one in built_from
            ):
                continue
            argument.written = f"{wanted}({spelled})"
            argument.typed = wanted

    def reread(self, node: _Node) -> None:
        """What else a program read a second time has written for it.

        Each is the same expression said the way the later passes read:
        `(*p).m` as `p->m`, `(*p)[i]` as `p->operator[](i)`, a conditional
        between two objects as the one its address was chosen of, and one
        between pointers to a class and to its base as two of the base's.
        """

        unit = self.unit
        if node.written is not None:
            return
        if node.kind == "member" and node.symbol == ".":
            begun = self.reached(node.kids[0])
            if begun.endswith("->"):
                node.written = begun + node.name
        elif node.kind == "index":
            owner = unit.class_of(self.type_of(node.kids[0]))
            begun = self.reached(node.kids[0])
            if owner is not None and begun.endswith("->") and unit.operator_of(
                owner, "[]", "binary"
            ):
                node.written = (
                    f"{begun}{self.F._operator_method_name('[]', False)}"
                    f"({self.emit(node.kids[1])})"
                )
        elif node.kind == "call":
            self.build_what_is_handed(node)
        elif node.kind == "choice":
            first, second = node.kids[1:]
            held, other = (
                " ".join(re.sub(r"\b(?:const|volatile|struct)\b|&", " ", str(one or "")).split())
                for one in (self.type_of(first), self.type_of(second))
            )
            asked = self.emit(node.kids[0])
            if held and held == other and held in unit.classes:
                if self.place_of(first) and self.place_of(second):
                    node.written = (
                        f"(*(({asked}) ? &({self.emit(first)}) : &({self.emit(second)})))"
                    )
            elif held.endswith("*") and other.endswith("*") and held != other:
                one, two = held[:-1].strip(), other[:-1].strip()
                if one in unit.classes and two in unit.classes:
                    if two in self.first_bases(one):
                        node.typed = other
                        node.written = (
                            f"(({asked}) ? ({two} *)({self.emit(first)}) "
                            f": {self.emit(second)})"
                        )
                    elif one in self.first_bases(two):
                        node.typed = held
                        node.written = (
                            f"(({asked}) ? {self.emit(first)} "
                            f": ({one} *)({self.emit(second)}))"
                        )

    def emit(self, node: _Node) -> str:
        if node.written is not None:
            return node.written
        out = []
        at = node.start
        for kid in sorted(node.kids, key=lambda one: one.start):
            out.append(self.text[at: kid.start])
            out.append(self.emit(kid))
            at = kid.end
        out.append(self.text[at: node.end])
        return "".join(out)

    def render(self, node: _Node) -> None:
        """Write a use of a named operator as the call it is."""

        kids = node.kids
        form = node.form
        if form == "binary":
            node.written = f"{self.reached(kids[0])}{node.via}({self.emit(kids[1])})"
        elif form == "between":
            node.written = f"{node.via}({self.emit(kids[0])}, {self.emit(kids[1])})"
        elif form == "unequal":
            node.written = (
                f"(!{self.receiver(kids[0])}.{node.via}({self.emit(kids[1])}))"
            )
        elif form == "unary" and node.via in self.unit.free:
            node.written = f"{node.via}({self.emit(kids[0])})"
        elif form == "unary":
            node.written = f"{self.receiver(kids[0])}.{node.via}()"
        elif form == "postfix":
            node.written = f"{self.receiver(kids[0])}.{node.via}(0)"
        elif form == "arrow":
            node.written = f"{self.receiver(kids[0])}.{node.via}()->{node.name}"
        elif form == "converted":
            node.written = f"{self.receiver(kids[0])}.{node.via}()"

    def could_be(self, node: _Node) -> bool:
        """Whether an operand whose type cannot be read might be such an object."""

        return (
            self.unit.strict
            and self.unit.suspects.search(self.source(node)) is not None
        )

    def unread(self, node: _Node, symbol: str) -> None:
        raise _Refused(
            node.start,
            f"py2bin cannot read the type of `{' '.join(self.source(node).split())}` "
            f"here, and an operator{symbol} of this file can throw. py2bin "
            f"writes a use of an operator that throws as a call it can test "
            f"after, and has to know whether the operand is an object of that "
            f"class to do it; give the operand a variable of its own, declared "
            f"with its type, on a line before this one",
        )

    def named_operator(self, owner: str, symbol: str, kind: str):
        found = self.unit.operator_of(owner, symbol, kind)
        return found[0] if found and found[0].name else None

    def use(self, node: _Node, operand: _Node, symbol: str, kind: str, form: str) -> bool:
        """Write `node` as a call of the named operator its operand has, if any."""

        unit = self.unit
        held = self.type_of(operand)
        if held is None:
            if self.could_be(operand):
                self.unread(operand, symbol)
            return False
        owner = unit.class_of(held)
        if owner is None:
            return False
        if form == "unequal" and unit.operator_of(owner, "!=", "binary"):
            return False
        found = self.named_operator(owner, symbol, kind)
        if found is None:
            return False
        node.via = found.name
        node.form = form
        self.render(node)
        node.typed = "bool" if form == "unequal" else found.returns
        if form == "binary":
            chosen = unit.told_apart(
                unit.operator_of(owner, symbol, kind), self.type_of(node.kids[1])
            )
            node.typed = chosen.returns if chosen is not None else None
        node.asked = form != "arrow"
        if len(node.kids) > 1:
            node.kids[1].wants = self.operand_wanted(owner, symbol, found, node.kids[1])
        node.kids[0].wants = ""
        return True

    def walk(self, node: _Node) -> None:
        """Write each use of a named operator under this node, innermost first."""

        unit = self.unit
        for kid in node.kids:
            self.walk(kid)
        if unit.rereading:
            self.reread(node)
        self.place(node)
        kind = node.kind
        symbols = unit.symbols
        if kind == "binary" and (node.symbol, "binary") in symbols:
            if self.use(node, node.kids[0], node.symbol, "binary", "binary"):
                return
        if kind == "binary" and node.symbol in unit.standing:
            left, right = (self.type_of(kid) for kid in node.kids)
            owner = unit.class_of(right)
            if owner is not None and unit.class_of(left) is None and left is not None:
                fits = [
                    one for _first, second, one in unit.standing[node.symbol]
                    if unit.class_of(second) in unit.every_base(owner)
                ]
                if fits:
                    node.via, node.form = fits[0].name, "between"
                    self.render(node)
                    answers = {one.returns for one in fits}
                    node.typed = answers.pop() if len(answers) == 1 else None
                    node.asked = True
                    return
        if kind == "binary" and node.symbol == "!=" and ("==", "binary") in symbols:
            if self.use(node, node.kids[0], "==", "binary", "unequal"):
                return
        if kind == "assign" and node.symbol == "=" and ("=", "binary") in symbols:
            owner = unit.class_of(self.type_of(node.kids[0]))
            if (
                owner is not None
                and not unit.operator_of(owner, "=", "binary")
                and not self.F._is_a_shipped_class(
                    (unit.owner_at(node.start) or "").split("__")[0]
                )
                and unit.class_of(self.type_of(node.kids[1])) in (owner, None)
                and unit.assigned_by_parts_that_throw(owner)
            ):
                raise _Refused(
                    node.start,
                    f"`{' '.join(self.source(node).split())}` assigns each part of {owner} "
                    f"in turn, and the operator= of one of them can throw; py2bin tests for "
                    f"that after a call. Give {owner} an operator= of its own that assigns "
                    f"its members",
                )
        if kind == "assign" and (node.symbol, "binary") in symbols:
            if self.use(node, node.kids[0], node.symbol, "binary", "binary"):
                return
        if kind == "unary" and (node.symbol, "unary") in symbols:
            if self.use(node, node.kids[0], node.symbol, "unary", "unary"):
                return
        if kind == "postfix" and (node.symbol, "postfix") in symbols:
            if self.use(node, node.kids[0], node.symbol, "postfix", "postfix"):
                return
        if kind == "member" and node.symbol == "->" and ("->", "unary") in symbols:
            if self.use(node, node.kids[0], "->", "unary", "arrow"):
                return
        if kind == "binary" and node.symbol == "<<" and unit.chained:
            held = self.type_of(node.kids[0])
            owner = unit.class_of(held)
            if owner is not None and any(
                one in unit.chained for one in unit.every_base(owner)
            ):
                # Not where what is inserted is known not to be an object:
                # `out << l.v`, an `int`, is the library's own insertion,
                # and the one that throws takes an object of a class.
                if not unit.scalar(self.type_of(node.kids[1])):
                    node.form = "chained"

    def operand_wanted(self, owner: str, symbol: str, found: _Operator, operand=None):
        """What the right operand of a named operator is taken as."""

        every = self.unit.operator_of(owner, symbol, found.kind)
        return self.wanted_by([one.parameters for one in every], 0, 1, operand)

    def wanted_by(self, lists: "list[str]", index: int, count: int, node=None):
        """What argument `index` of `count` is taken as, by those parameters.

        Asked for the node handed over, where there is one: an object is
        taken as itself by a form that takes its class, and is converted
        only where no form does. The class's spelling for the first, the
        type - or "scalar" where the forms take several - for the second,
        and None where nothing here can say.
        """

        F = self.F
        unit = self.unit
        taken: "set[str]" = set()
        for parameters in lists:
            parts = [part for part in F._split_arguments(parameters) if part.strip()]
            if parts == ["void"]:
                parts = []
            if "..." in parameters:
                return None
            needed = sum(1 for part in parts if "=" not in part)
            if not needed <= count <= len(parts):
                continue
            taken.add(_taken_as(parts[index]))
        if not taken:
            return None
        held = unit.class_of(self.type_of(node)) if node is not None else None
        if held is None:
            classes = {unit.class_of(one) for one in taken}
            if None not in classes:
                return " | ".join(sorted(one for one in classes if one))
            if len(taken) == 1:
                return next(iter(taken))
            if all(unit.scalar(one) for one in taken):
                return "scalar"
            return None
        family = unit.every_base(held)
        others: "set[str]" = set()
        for one in taken:
            owner = unit.class_of(one)
            if owner is None:
                others.add(one)
            elif owner in family:
                return held  # taken as the object it is
            elif self.built_from(owner, family):
                return owner  # built from it, which is refused where it matters
        if not others:
            return None
        if len(others) == 1:
            return next(iter(others))
        if all(unit.scalar(one) for one in others):
            return "scalar"
        return None

    def built_from(self, owner: str, family: "list[str]") -> bool:
        """Whether `owner` has a constructor taking one of `family` alone."""

        for _result, parameters, *_rest in self.unit.functions.get((owner, owner), ()):
            parts = [part for part in self.F._split_arguments(parameters) if part.strip()]
            if not parts or any("=" not in part for part in parts[1:]):
                continue
            first = re.sub(r"=.*$", "", parts[0], flags=re.S)
            words = _strip(first).replace("*", " * ").split()
            if words and "*" not in words and words[0] in family:
                return True
        return False

    def parameter_wanted(self, owner, name: str, index: int, count: int, node=None):
        """What a call of `name` takes as its argument `index`."""

        lists = [
            parameters for _result, parameters, *_rest in self.unit.methods_of(owner, name)
        ]
        if not lists and owner is None and self.unit.lenient:
            lists = self.unit.declared_alone(name)
        if owner is not None and name == owner:
            # A class is built from another of itself whether or not it
            # says so.
            if count == 1:
                lists = lists + [f"const {owner} &other"]
        if not lists:
            return None
        return self.wanted_by(lists, index, count, node)

    def place(self, node: _Node) -> None:
        """Say what each operand of this node is taken as, for a conversion."""

        unit = self.unit
        if not unit.converting:
            return
        kind = node.kind
        kids = node.kids
        if kind == "paren":
            kids[0].wants = "same"
        elif kind == "comma":
            for kid in kids:
                kid.wants = ""
        elif kind == "choice":
            kids[0].wants = "bool"
            kids[1].wants = None
            kids[2].wants = None
            if unit.lenient:
                # `on ? flag : 0`: beside a number, the object is one too.
                for one, other in (kids[1:3], kids[2:0:-1]):
                    one.wants = "scalar" if unit.scalar(self.type_of(other)) else ""
        elif kind == "cast":
            kids[0].wants = node.name
            kids[0].spelled = True
        elif kind == "keyword":
            kids[0].wants = ""
        elif kind == "member":
            kids[0].wants = ""
        elif kind == "index":
            kids[0].wants = ""
            held = self.type_of(kids[0])
            if held is not None and "*" in str(held):
                kids[1].wants = self.F._as_wide_as_a_pointer()
            else:
                owner = unit.class_of(held)
                kids[1].wants = (
                    self.wanted_by(
                        [one.parameters for one in unit.operator_of(owner, "[]", "binary")],
                        0, 1, kids[1],
                    )
                    if owner is not None
                    else None
                )
                if owner is not None and unit.lenient and not unit.operator_of(
                    owner, "[]", "binary"
                ):
                    # `text[0]` on a class that converts to a pointer.
                    kids[0].wants = "scalar"
                    kids[1].wants = self.F._as_wide_as_a_pointer()
        elif kind == "postfix":
            kids[0].wants = ""
        elif kind == "unary":
            if node.symbol == "&":
                kids[0].wants = ""
            elif node.symbol == "!":
                held = self.type_of(kids[0])
                owner = unit.class_of(held)
                kids[0].wants = (
                    "" if owner is not None and unit.operator_of(owner, "!", "unary")
                    else "bool"
                )
            else:
                held = self.type_of(kids[0])
                owner = unit.class_of(held)
                kids[0].wants = (
                    "" if owner is not None and unit.operator_of(owner, node.symbol, "unary")
                    else "scalar"
                )
        elif kind == "assign":
            kids[0].wants = ""
            held = self.type_of(kids[0])
            owner = unit.class_of(held)
            if owner is not None:
                found = unit.operator_of(owner, node.symbol, "binary")
                if found:
                    kids[1].wants = self.wanted_by(
                        [one.parameters for one in found], 0, 1, kids[1]
                    )
                elif node.symbol == "=":
                    kids[1].wants = owner
                else:
                    kids[1].wants = None
            elif held is not None and unit.scalar(held):
                kids[1].wants = str(held)
            else:
                kids[1].wants = None
        elif kind == "binary":
            if node.symbol in ("&&", "||"):
                for kid in kids:
                    kid.wants = "bool"
                return
            left = self.type_of(kids[0])
            right = self.type_of(kids[1])
            owner = unit.class_of(left)
            symbol = node.symbol
            if unit.lenient and unit.taken_between(symbol, left, right):
                kids[0].wants = ""
                kids[1].wants = ""
                return
            found = unit.operator_of(owner, symbol, "binary") if owner else []
            if not found and owner and symbol == "!=":
                found = unit.operator_of(owner, "==", "binary")
            if found:
                kids[0].wants = ""
                kids[1].wants = self.wanted_by(
                    [one.parameters for one in found], 0, 1, kids[1]
                )
                return
            # No operator of the left operand's class: arithmetic, where an
            # object beside a number is converted to one.
            other = unit.class_of(right)
            if owner is not None and other is not None:
                kids[0].wants = "scalar" if unit.lenient else None
                kids[1].wants = "scalar" if unit.lenient else None
            elif owner is not None:
                kids[0].wants = "scalar" if unit.scalar(right) else None
                kids[1].wants = ""
            elif other is not None:
                kids[1].wants = "scalar" if unit.scalar(left) else None
                kids[0].wants = ""
            else:
                kids[0].wants = ""
                kids[1].wants = ""
        elif kind == "call":
            callee = kids[0]
            callee.wants = ""
            arguments = kids[1:]
            count = len(arguments)
            owner = None
            name = None
            if callee.kind == "name":
                name = callee.name.split("::")[-1]
                if name in (self.F._MEMBER_INIT,) and count == 2 and self.owner:
                    held = self.member_type(self.owner, self.source(arguments[0]).strip())
                    arguments[0].wants = ""
                    if held is None:
                        arguments[1].wants = None
                    elif unit.class_of(held):
                        arguments[1].wants = self.parameter_wanted(
                            unit.class_of(held), unit.class_of(held), 0, 1, arguments[1]
                        )
                    else:
                        arguments[1].wants = str(held)
                    return
                if name == self.F._MEMBER_INIT and arguments:
                    held = (
                        self.member_type(self.owner, self.source(arguments[0]).strip())
                        if self.owner else None
                    )
                    arguments[0].wants = ""
                    for index, argument in enumerate(arguments[1:]):
                        argument.wants = (
                            self.parameter_wanted(
                                unit.class_of(held), unit.class_of(held), index, count - 1,
                                argument,
                            )
                            if held is not None and unit.class_of(held)
                            else None
                        )
                    return
                if name == self.F._BASE_INIT and self.owner:
                    bases = unit.bases.get(self.owner) or []
                    for index, argument in enumerate(arguments):
                        argument.wants = (
                            self.parameter_wanted(bases[0], bases[0], index, count, argument)
                            if bases else None
                        )
                    return
                if name in unit.classes:
                    owner = name
                elif all(word in _FUNDAMENTAL for word in callee.name.split()):
                    for argument in arguments:
                        argument.wants = callee.name
                        argument.spelled = True
                    return
                elif self.owner is not None and "::" not in callee.name and unit.methods_of(
                    self.owner, name
                ):
                    owner = self.owner
                elif not unit.methods_of(None, name):
                    held = self.type_of(callee)
                    called = unit.class_of(held)
                    if called is not None:
                        found = unit.operator_of(called, "()", "binary")
                        for index, argument in enumerate(arguments):
                            argument.wants = self.wanted_by(
                                [one.parameters for one in found], index, count, argument
                            )
                        return
            elif callee.kind == "member":
                name = callee.name
                held = self.type_of(callee.kids[0])
                spelled = str(held) if held is not None else ""
                if callee.symbol == "->" and "*" in spelled:
                    spelled = spelled.rstrip().rstrip("*").strip()
                owner = unit.class_of(spelled)
                for one in unit.operators:
                    if one.name == name:
                        for index, argument in enumerate(arguments):
                            argument.wants = self.wanted_by(
                                [
                                    other.parameters
                                    for other in unit.operators
                                    if other.name == name
                                ],
                                index, count, argument,
                            )
                        return
                if owner is None:
                    for argument in arguments:
                        argument.wants = None
                    return
            if name is None:
                for argument in arguments:
                    argument.wants = None
                return
            for index, argument in enumerate(arguments):
                argument.wants = self.parameter_wanted(owner, name, index, count, argument)
        elif kind in ("list", "new"):
            for kid in kids:
                kid.wants = None

    def convert(self, node: _Node, wants) -> None:
        """Write the conversions the places under this node ask for.

        After every operator use has been written: what a node is taken as
        is its parent's to say, and an object of a class whose conversion
        can throw, standing where something that is not that class is
        taken, is the call of that conversion.
        """

        unit = self.unit
        if node.kind == "paren" and node.written is None:
            node.kids[0].spelled = node.spelled
            self.convert(node.kids[0], wants)
            return
        if unit.lenient and node.kind == "choice" and wants:
            # `int n = on ? a : b;`: each is taken as the whole is.
            for arm in node.kids[1:]:
                if unit.class_of(self.type_of(arm)) is not None:
                    arm.wants = wants
        for kid in node.kids:
            self.convert(kid, kid.wants)
        if unit.lenient and any(kid.kind == "converted" for kid in node.kids):
            node.asked = node.via is not None  # what it is may have changed
        if node.via is not None:
            self.render(node)
        if wants == "":
            return
        held = self.type_of(node)
        if held is None and unit.lenient:
            return
        if held is None:
            if node.kind in (
                "name", "member", "call", "index", "choice", "unary", "postfix"
            ) and unit.suspects_converting.search(self.source(node)):
                self.unread(node, " (a conversion)")
            return
        owner = unit.class_of(held)
        if owner is None:
            return
        conversions = unit.conversions_of(owner)
        if conversions:
            self.converted(node, owner, conversions, wants)

    def chosen_unasked(self, node: _Node, owner: str, wants) -> "_Operator | None":
        """The conversion an object of `owner` goes through to be a `wants`.

        The one that answers that type, or the only one there is that answers
        a number or an address where one of those is wanted. An `explicit`
        one is for a cast or a condition to use, and is written where those
        are.
        """

        unit = self.unit
        if wants is None:
            return None
        asked = node.spelled or wants == "bool"
        every = [
            one for one in unit.every_conversion_of(owner)
            if asked or not one.explicit
        ]
        wanted = str(wants)
        classes = {unit.class_of(one) for one in wanted.split("|")}
        if None not in classes:
            if classes & set(unit.every_base(owner)):
                return None  # taken as the object it is
            exact = [one for one in every if unit.class_of(one.symbol) in classes]
            return exact[0] if len(exact) == 1 else None
        every = [one for one in every if unit.scalar(one.symbol)]

        def answers(spelled: str) -> str:
            return " ".join(_strip(spelled).replace("_Bool", "bool").split())

        exact = [one for one in every if answers(one.symbol) == answers(wanted)]
        if exact:
            return exact[0]
        # A `const` form and one that is not are one conversion.
        return every[0] if len({answers(one.symbol) for one in every}) == 1 else None

    def converted(self, node: _Node, owner: str, conversions, wants) -> None:
        unit = self.unit
        if unit.lenient:
            chosen = self.chosen_unasked(node, owner, wants)
            if chosen is not None and chosen.name:
                self.write_conversion(node, chosen)
            return
        said = " ".join(self.source(node).split())
        described = ", ".join(sorted({f"operator {one.symbol}" for one in conversions}))
        if wants is None:
            raise _Refused(
                node.start,
                f"{described} of {owner} can throw, and `{said}` is an object "
                f"of that class used where py2bin cannot tell whether it is "
                f"converted. py2bin writes a conversion that throws as a call "
                f"it can test after, and has to know where one happens to do "
                f"it; write the conversion out - a `static_cast` to the type "
                f"wanted - or give the value a variable of its own on a line "
                f"before this one",
            )
        wanted = str(wants)
        target = wanted
        if wanted not in ("bool", "scalar"):
            choices = [one.strip() for one in wanted.split("|")]
            if all(unit.class_of(one) for one in choices):
                # Taken as the class itself, or as one it derives from.
                family = unit.every_base(owner)
                if any(unit.class_of(one) in family for one in choices):
                    return
                raise _Refused(
                    node.start,
                    f"{described} of {owner} can throw, and `{said}` is handed "
                    f"where a {wanted} is taken - which would be built from it "
                    f"through that conversion. py2bin does not follow a "
                    f"conversion made on the way into a constructor; convert "
                    f"it on a line of its own first",
                )
            target = _strip(wanted)
            if target in ("_Bool",):
                target = "bool"
        every = unit.every_conversion_of(owner)

        def answers(one) -> str:
            spelled = _strip(one.symbol)
            return "bool" if spelled == "_Bool" else spelled

        chosen = None
        if target != "scalar":
            exact = [one for one in every if answers(one) == target]
            if exact:
                chosen = exact[0]
        if chosen is None:
            if len(every) != 1:
                raise _Refused(
                    node.start,
                    f"{described} of {owner} can throw, and {owner} converts "
                    f"to more than one type. py2bin cannot tell which "
                    f"conversion `{said}` takes here; write it out with a "
                    f"`static_cast`",
                )
            chosen = every[0]
        if not chosen.name:
            return  # a conversion of this class that does not throw
        self.write_conversion(node, chosen)

    def write_conversion(self, node: _Node, chosen: _Operator) -> None:
        """Make this node the call of `chosen` on what it was."""

        inner = _Node(node.kind, node.start, node.end, node.kids, node.symbol, node.name)
        inner.written = node.written
        inner.typed = node.typed
        inner.asked = node.asked
        inner.via = node.via
        inner.form = node.form
        inner.wants = ""
        if self.unit.lenient and inner.via is None:
            self.name_the_operator(inner)
        node.kind = "converted"
        node.kids = [inner]
        node.via = chosen.name
        node.form = "converted"
        node.written = None
        self.render(node)
        node.typed = chosen.symbol
        node.asked = True

    def name_the_operator(self, node: _Node) -> None:
        """Write `!f` as `f.op_not()` where that answers an object.

        What is asked of an operator's answer is asked of a call, which the
        passes below give somewhere to put it.
        """

        unit = self.unit
        while node.kind == "paren":
            node = node.kids[0]
        if node.kind not in ("unary", "binary", "postfix") or node.via is not None:
            return
        owner = unit.class_of(self.type_of(node.kids[0]))
        found = unit.operator_of(owner, node.symbol, node.kind) if owner else []
        if not found or any("&" in one.returns for one in found) or any(
            unit.class_of(one.returns) is None or one.free for one in found
        ):
            return
        name = self.F._operator_method_name(node.symbol, node.kind != "binary")
        if node.kind == "postfix":
            name = self.F._POSTFIX.get(name, name)
        node.via = name
        node.form = "binary" if node.kind == "binary" else "unary"
        self.render(node)

    def check_chains(self, tree: _Node) -> None:
        """Refuse a throwing `<<` that is not written as a statement's chain."""

        def inside(node: _Node, allowed: bool) -> None:
            if node.kind == "binary" and node.symbol == "<<" and node.form == "chained":
                if not allowed:
                    raise _Refused(
                        node.start,
                        "an operator<< of this file can throw, and this use of "
                        "it is not a statement of its own. py2bin follows an "
                        "insertion that can throw where the statement is the "
                        "chain - `out << a << b;`, starting from a name - and "
                        "tests after each one; written inside another "
                        "expression it is not followed. Give it a statement "
                        "of its own",
                    )
                inside(node.kids[0], True)
                inside(node.kids[1], False)
                return
            if node.kind == "binary" and node.symbol == "<<" and allowed:
                inside(node.kids[0], True)
                inside(node.kids[1], False)
                return
            if allowed and node.kind in ("name", "member"):
                root = node
                while root.kind == "member":
                    root = root.kids[0]
                if root.kind == "name":
                    return
            for kid in node.kids:
                inside(kid, False)

        # Only a statement that is the chain: an `if (out << a)` or a
        # `return out << a;` is asked something after the insertion, and
        # nothing tests the flag in between.
        inside(tree, bool(getattr(tree, "own", False)))

    def run(self) -> None:
        unit = self.unit
        self.at = 0
        self.block(len(self.tokens))
        for tree in self.trees:
            self.walk(tree)
            if unit.chained:
                self.check_chains(tree)
            if unit.converting:
                if isinstance(tree.wants, tuple):
                    # An argument a declaration builds its object from.
                    _ctor, owner, index, count = tree.wants
                    tree.wants = self.parameter_wanted(owner, owner, index, count, tree)
                self.convert(tree, tree.wants)
            written = self.emit(tree)
            if written != self.text[tree.start: tree.end]:
                self.edits.append((tree.start, tree.end, written))


class _Unread(Exception):
    """What is here is not an expression this reads; it is left as it stands."""


def name_throwing_operators(text: str, filename: str, frontend) -> "tuple[str, set[str]]":
    """The text with each operator that can throw named, and its uses written.

    Answers the text and the names it gave, which are methods from here on.
    """

    F = frontend
    if "operator" not in text and not F._EVERY_OPERATOR_NAMED:
        return text, set()
    unit = _Unit(text, filename, F)
    unit.read_operators()
    if not unit.operators and not F._EVERY_OPERATOR_NAMED:
        return text, set()
    unit.read_functions()
    unit.settle_throwing()
    if F._EVERY_OPERATOR_NAMED:
        unit.settle_every_other()
        unit.name_what_is_between()
    elif not any(one.throws for one in unit.operators):
        return text, set()
    unit.choose_names()
    named = [one for one in unit.operators if one.name]
    if not named and not unit.chained and not F._EVERY_OPERATOR_NAMED:
        return text, set()
    unit.rereading = F._EVERY_OPERATOR_NAMED
    written = _written(unit, named)
    if F._EVERY_OPERATOR_NAMED:
        written = _calls_out_of_parentheses(written, F)
    return written, set(unit.named)


def _calls_out_of_parentheses(text: str, F) -> str:
    """`(u.plus(w)).times(2)` as `u.plus(w).times(2)`: one chain of calls."""

    bare = F._without_literals(text)
    for found in reversed(list(re.finditer(r"\)(?=\s*\.\s*__py2bin_op_)", bare))):
        opened = F._opening_paren(bare, found.start())
        if opened < 0 or re.search(r"[\w)\]>]\s*$", bare[:opened]) and not re.search(
            r"\breturn\s*$", bare[:opened]
        ):
            continue
        inside = bare[opened + 1: found.start()]
        while re.search(r"\([^()]*\)", inside):
            inside = re.sub(r"\([^()]*\)", "", inside)
        if re.fullmatch(r"\s*[A-Za-z_]\w*(?:(?:\.|->)[A-Za-z_]\w*)+\s*", inside) is None:
            continue
        # One space for each, so nothing found further on has moved.
        text = f"{text[:opened]} {text[opened + 1: found.start()]} {text[found.end():]}"
        bare = f"{bare[:opened]} {bare[opened + 1: found.start()]} {bare[found.end():]}"
    return text


def write_conversions(text: str, filename: str, frontend) -> str:
    """The text with each conversion that happens unasked written as a call.

    `int n = count;` where `count` is an object with an `operator int()` is
    the call of it, and so is what stands beside a number, what a function
    that answers one returns, and what is handed where one is taken. C has
    no such thing to leave it to: handed a struct it says so, and handed the
    address a reference is, a `bool` was made of that - which is never false.

    The operator becomes a method of the name it has always had in the C,
    and each use the call of it. An `explicit` one is left to where it is
    asked for, and so is a use whose type cannot be read: that is an object
    where C wants a number, which it reports.
    """

    F = frontend
    if re.search(r"\boperator\s+[A-Za-z_]", text) is None:
        return text
    unit = _Unit(text, filename, F)
    unit.lenient = True
    unit.read_operators()
    aliased = F._tags_a_typedef_names(text)
    for one in unit.operators:
        if (
            one.kind == "conv"
            and not one.explicit
            and one.owner in unit.classes
            and (unit.scalar(one.symbol) or unit.class_of(one.symbol) is not None)
            and aliased.get(_strip(one.symbol)) not in unit.classes
        ):
            one.name = f"{F._CONVERSION_PREFIX}{F._type_code(one.symbol)}"
    named = [one for one in unit.operators if one.name]
    if not named:
        return text
    unit.read_functions()
    return re.sub(
        r"(\.|->)\s*operator\s+((?:const\s+)?[A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)*[\s*]*)\(\s*\)",
        lambda found: f"{found.group(1)}{F._CONVERSION_PREFIX}{F._type_code(found.group(2))}()",
        _written(unit, named),
    )


def _written(unit: _Unit, named: "list[_Operator]") -> str:
    """The text with each use of a named operator the call of it."""

    F = unit.F
    text, filename = unit.text, unit.filename
    unit.symbols = {(one.symbol, one.kind) for one in named if one.kind != "conv"}
    conversions: "dict[str, list[_Operator]]" = {}
    every_conversion: "dict[str, list[_Operator]]" = {}
    for one in unit.operators:
        if one.kind == "conv" and one.owner is not None:
            every_conversion.setdefault(one.owner, []).append(one)
            if one.name:
                conversions.setdefault(one.owner, []).append(one)

    def conversions_of(owner: str) -> "list[_Operator]":
        found = []
        for base in unit.every_base(owner):
            found.extend(conversions.get(base, ()))
        return found

    def every_conversion_of(owner: str) -> "list[_Operator]":
        found = []
        for base in unit.every_base(owner):
            found.extend(every_conversion.get(base, ()))
        return found

    unit.conversions_of = conversions_of
    unit.every_conversion_of = every_conversion_of
    unit.converting = bool(conversions)

    # The classes whose objects a use could be on, and every name that could
    # hold one: a function that mentions none of them is not read at all.
    owners = {one.owner for one in named if one.owner is not None} | set(unit.chained)
    changed = True
    while changed:
        changed = False
        for name in unit.classes:
            if name not in owners and any(
                base in owners for base in unit.every_base(name)[1:]
            ):
                owners.add(name)
                changed = True
    bare = unit.bare
    carriers = set(owners)
    spelled = "|".join(re.escape(one) for one in sorted(carriers, key=len, reverse=True))
    holders: "set[str]" = set()
    for found in re.finditer(
        rf"(?<![\w])(?:{spelled})\b\s*[*&\s]*\s*([A-Za-z_]\w*)", bare
    ):
        holders.add(found.group(1))
    holders -= {"operator", "const", "volatile"}
    for alias, tag in F._tags_a_typedef_names(text).items():
        if tag in carriers:
            carriers.add(alias)
    # A class that holds one, or answers one, carries them too.
    for head in F._CLASS_HEAD.finditer(bare):
        if head.group(2) in carriers:
            continue
        try:
            shut = F._matching(bare, head.end() - 1)
        except ValueError:
            continue
        if re.search(rf"(?<![\w])(?:{spelled})\b", bare[head.end(): shut]):
            carriers.add(head.group(2))
    every = "|".join(
        re.escape(one) for one in sorted(carriers | holders, key=len, reverse=True)
    )
    unit.suspects = re.compile(
        "" if unit.rereading else rf"(?<![\w])(?:{every})\b"
    )
    converting_owners = set(conversions)
    for name in unit.classes:
        if any(base in conversions for base in unit.every_base(name)):
            converting_owners.add(name)
    if converting_owners:
        owned = "|".join(
            re.escape(one) for one in sorted(converting_owners, key=len, reverse=True)
        )
        keepers = {
            found.group(1)
            for found in re.finditer(
                rf"(?<![\w])(?:{owned})\b\s*[*&\s]*\s*([A-Za-z_]\w*)", bare
            )
        } - {"operator", "const", "volatile"}
        unit.suspects_converting = re.compile(
            r"(?<![\w])(?:"
            + "|".join(
                re.escape(one)
                for one in sorted(converting_owners | keepers, key=len, reverse=True)
            )
            + r")\b"
        )
    else:
        unit.suspects_converting = re.compile(r"(?!x)x")

    edits: "list[tuple[int, int, str]]" = []
    for match, closing, name, returns in F._every_body(text):
        opening = match.end() - 1
        if unit.suspects.search(bare, match.start(), closing) is None:
            continue
        owner = unit.owner_of(match)
        if match.re is F._OPERATOR_DEFINITION or unit.lenient:
            held = next(
                (
                    one for one in unit.operators
                    if one.body is not None and one.body[0] == opening
                ),
                None,
            )
            if held is not None:
                owner = None if held.free else held.owner
                returns = held.returns
        parameters = match.group(3) if match.re is F._OPERATOR_DEFINITION else match.group(2)
        body = _Body(
            unit, opening + 1, closing - 1, owner, F._result_spelling(returns), parameters
        )
        if name == owner or name.startswith("~"):
            body.returns = ""
        try:
            body.run()
        except _Refused as refused:
            raise F.CppTranslationError(
                filename, F._line_of(text, refused.at), refused.message
            ) from None
        edits.extend(body.edits)

    # And the operators themselves, under their names.
    for one in named:
        if one.kind == "conv":
            edits.append((one.start, one.start + len("operator"), ""))
            symbol_at = bare.index("(", one.start)
            # `operator int` -> `int NAME`
            between = text[one.start + len("operator"): symbol_at]
            edits.append((one.start + len("operator"), symbol_at, f"{between.strip()} {one.name}"))
            if one.qualified:
                # `Ratio::operator double() const {`: the type goes first.
                scope = re.search(r"[A-Za-z_]\w*\s*::\s*$", bare[: one.start])
                edits[-2:] = [
                    (scope.start(), symbol_at,
                     f"{between.strip()} {one.qualified}::{one.name}")
                ]
            ahead = bare[max(0, one.start - 60): one.start]
            marked = re.search(r"\bexplicit\s*$", ahead)
            if marked is not None:
                begin = one.start - (len(ahead) - marked.start())
                edits.append((begin, one.start, ""))
        else:
            symbol_at = bare.index("(", one.start)
            edits.append((one.start, symbol_at, one.name))
    out: "list[str]" = []
    last = 0
    for start, end, written in sorted(edits, key=lambda item: (item[0], item[1])):
        if start < last:
            continue
        out.append(text[last:start])
        out.append(written)
        last = end
    out.append(text[last:])
    return "".join(out)
