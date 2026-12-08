"""Keep each file's `static` names to that file when files are joined.

py2bin has no linker: a project of several files is compiled as one
translation unit. Everything about that is what C says a program of several
files means, except one thing - a name declared `static` at file scope
belongs to its file, and two files may each have one of the same name.
Joined, they are one name defined twice. This gives the private one a
spelling of its own before the files meet.

It reads tokens, not a syntax tree, and that is deliberate: it runs before
the preprocessor and, for C++, before the translator, on text neither has
seen. What it needs from the text is small - which names stand at file
scope, and where each use of one is - and a comment or a literal is a token
of its own, so nothing inside one is ever read as code.
"""

from __future__ import annotations

import re

#: The words whose braces hold members rather than statements.
_HOLDS_MEMBERS = ("struct", "union", "class")

_C_TOKEN = re.compile(
    r"""
      (?P<comment>/\*.*?\*/|//[^\n]*)
    | (?P<literal>(?:u8|[uUL])?"(?:\\.|[^"\\\n])*"|(?:[uUL])?'(?:\\.|[^'\\\n])*')
    | (?P<word>[A-Za-z_]\w*)
    | (?P<number>\.?\d(?:[eEpP][+-]|[\w.])*)
    | (?P<arrow>->|::)
    | (?P<newline>\n)
    | (?P<space>[ \t\r\f\v]+|\\\n)
    | (?P<other>.)
    """,
    re.S | re.X,
)

#: Words that stand where a name could and are not one.
_C_NOT_A_NAME = frozenset(
    """auto break case char const continue default do double else enum extern
    float for goto if inline int long register restrict return short signed
    sizeof static struct switch typedef union unsigned void volatile while
    _Bool _Complex _Atomic _Noreturn _Alignas _Alignof _Static_assert
    _Thread_local __inline __inline__ __restrict __attribute__ __declspec
    __cdecl __stdcall __fastcall
    bool class constexpr consteval constinit decltype delete explicit false
    final friend mutable namespace new noexcept nullptr operator override
    private protected public static_assert template this thread_local true
    typename using virtual wchar_t char8_t char16_t char32_t""".split()
)


def _c_tokens(text: str) -> "list[tuple[str, str, int]]":
    """A C file as (kind, text, offset), every character accounted for.

    Comments and literals are tokens of their own, so a brace or a name
    inside one is never read as code. A line that begins with `#` is marked
    as a directive up to its end, continuation lines included.
    """

    tokens: "list[tuple[str, str, int]]" = []
    at_line_start = True
    in_directive = False
    for match in _C_TOKEN.finditer(text):
        kind = match.lastgroup or "other"
        piece = match.group()
        if kind == "newline":
            in_directive = False
            at_line_start = True
            tokens.append((kind, piece, match.start()))
            continue
        if kind in ("space", "comment"):
            tokens.append((kind, piece, match.start()))
            continue
        if at_line_start and piece == "#":
            in_directive = True
        at_line_start = False
        tokens.append(
            ("directive:" + kind if in_directive else kind, piece, match.start())
        )
    return tokens


def _file_scope_names(text: str) -> "tuple[set[str], set[str]]":
    """The names a C file declares at file scope: (kept to itself, all).

    Read from the tokens outside every brace and every directive. A
    declaration is what stands between two `;` there, or ahead of a function's
    body; its names are what each declarator names - the word ahead of the
    parameter list, the word inside `(*name)`, or the last word otherwise.
    """

    private: "set[str]" = set()
    every: "set[str]" = set()
    braces = 0
    parens = 0
    #: The declaration being read, as its file-scope tokens. A parenthesised
    #: group is one entry: ("(", the words inside it, whether it began `*`).
    head: "list[object]" = []
    group: "list[str] | None" = None
    group_points = False
    body_follows_function = False

    def finish() -> None:
        words = [one for one in head if isinstance(one, str)]
        if "typedef" in words or not head:
            return
        static = "static" in words
        declarators: "list[list[object]]" = [[]]
        for one in head:
            if one == ",":
                declarators.append([])
            else:
                declarators[-1].append(one)
        for declarator in declarators:
            cut: "list[object]" = []
            for one in declarator:
                if one == "=":
                    break
                cut.append(one)
            named: "str | None" = None
            for index, one in enumerate(cut):
                if isinstance(one, tuple):
                    inner, points = one[1], one[2]
                    before = cut[index - 1] if index else None
                    if points and inner:
                        named = inner[-1]
                    elif isinstance(before, str) and before not in _C_NOT_A_NAME:
                        named = before
                    break
            else:
                plain = [
                    one for one in cut
                    if isinstance(one, str) and (one[0].isalpha() or one[0] == "_")
                    and one not in _C_NOT_A_NAME
                ]
                named = plain[-1] if plain else None
            if named is None:
                continue
            every.add(named)
            if static:
                private.add(named)

    for kind, piece, _at in _c_tokens(text):
        if kind in ("space", "comment", "newline") or kind.startswith("directive:"):
            continue
        if braces:
            if piece == "{":
                braces += 1
            elif piece == "}":
                braces -= 1
                if braces == 0 and body_follows_function:
                    head = []
                    body_follows_function = False
            continue
        if parens:
            if piece == "(":
                parens += 1
            elif piece == ")":
                parens -= 1
                if parens == 0:
                    head.append(("(", group or [], group_points))
                    group = None
                    continue
            if group is not None:
                if kind == "word" and piece not in _C_NOT_A_NAME and parens == 1:
                    group.append(piece)
                elif piece == "*" and not group and parens == 1:
                    group_points = True
            continue
        if piece == "(":
            parens = 1
            group = []
            group_points = False
        elif piece == "{":
            # A function's body where the declaration has a parameter list
            # and no `=`; otherwise a struct's members or an initialiser,
            # and the declaration goes on after it.
            is_function = (
                any(isinstance(one, tuple) for one in head)
                and "=" not in [one for one in head if isinstance(one, str)]
            )
            if is_function:
                finish()
                body_follows_function = True
            braces = 1
        elif piece == ";":
            finish()
            head = []
        elif kind in ("word", "number", "literal") or piece in ",=*[]":
            head.append(piece)
    return private, every


def statics_kept_apart(texts: "list[str]") -> "list[str]":
    """Give each file's own `static` names a spelling no other file has.

    Only the ones that would meet: a name one file keeps to itself with
    `static` and another file declares at file scope too. Every use of it in
    the file that keeps it is respelled - a call, its address, a local of
    the same name, which is then still the same local. A member is not: `.x`
    and `->x` and what is declared inside a struct belong to the struct,
    which a header may have given to more than one file. Nor is a name
    after `::`, which says whose it is.
    """

    if len(texts) < 2:
        return texts
    names = [_file_scope_names(text) for text in texts]
    made: "list[str]" = []
    for index, text in enumerate(texts):
        private = names[index][0]
        elsewhere: "set[str]" = set()
        for other, (_theirs, every) in enumerate(names):
            if other != index:
                elsewhere |= every
        meeting = private & elsewhere
        if not meeting:
            made.append(text)
            continue
        out: "list[str]" = []
        previous = ""
        #: Whether each open brace is a struct's or a union's member list.
        kinds: "list[bool]" = []
        recent: "list[str]" = []
        for kind, piece, _at in _c_tokens(text):
            base = kind.split(":")[-1]
            if base in ("space", "comment", "newline"):
                out.append(piece)
                continue
            if piece == "{":
                tagged = recent[-2:] if len(recent) >= 2 else recent
                kinds.append(
                    bool(recent)
                    and (
                        recent[-1] in _HOLDS_MEMBERS
                        or (len(tagged) == 2 and tagged[0] in _HOLDS_MEMBERS)
                    )
                )
            elif piece == "}" and kinds:
                kinds.pop()
            if (
                base == "word"
                and piece in meeting
                and previous not in (".", "->", "::")
                and not (kinds and kinds[-1])
            ):
                out.append(f"{piece}__py2bin_file{index + 1}")
            else:
                out.append(piece)
            previous = piece
            recent.append(piece)
            if len(recent) > 2:
                recent.pop(0)
        made.append("".join(out))
    return made


# --------------------------------------------------------------------------
# C++: what an unnamed namespace declares belongs to its file as well.

#: Words that open a class, and so a body of members.
_CLASS_KEYS = ("struct", "class", "union")

#: Words that can stand ahead of a parenthesis without being what is declared.
_NOT_DECLARED = _C_NOT_A_NAME | frozenset(
    "alignas alignof static_assert requires throw noexcept explicit "
    "__attribute__ __declspec decltype".split()
)


class KeptApartRefused(Exception):
    """A name that cannot be given to one file: which file, where, and why."""

    def __init__(self, index: int, line: int, message: str) -> None:
        super().__init__(message)
        self.index = index
        self.line = line
        self.message = message


def _significant(text: str) -> "list[tuple[str, str, int]]":
    """The tokens of a C++ file that are code: no space, comment or directive."""

    return [
        (kind, piece, at)
        for kind, piece, at in _c_tokens(text)
        if kind not in ("space", "comment", "newline")
        and not kind.startswith("directive:")
    ]


def _close_of(tokens: "list[tuple[str, str, int]]", index: int) -> int:
    """The index of the token closing the bracket at `index`."""

    pairs = {"(": ")", "[": "]", "{": "}"}
    opens = tokens[index][1]
    shuts = pairs[opens]
    depth = 0
    for at in range(index, len(tokens)):
        piece = tokens[at][1]
        if tokens[at][0] == "literal":
            continue
        if piece == opens:
            depth += 1
        elif piece == shuts:
            depth -= 1
            if depth == 0:
                return at
    return len(tokens) - 1


def _angle_close(tokens: "list[tuple[str, str, int]]", index: int) -> int:
    """The index of the `>` closing the `<` at `index`, as a template's list."""

    depth = 0
    at = index
    while at < len(tokens):
        piece = tokens[at][1]
        if tokens[at][0] != "literal":
            if piece in "([{":
                at = _close_of(tokens, at)
            elif piece == "<":
                depth += 1
            elif piece == ">":
                depth -= 1
                if depth == 0:
                    return at
            elif piece in ";":
                return at
        at += 1
    return len(tokens) - 1


class _Scopes:
    """What a C++ file declares at namespace scope, and where its classes are."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _significant(text)
        #: Declared inside an unnamed namespace, at any depth of namespaces.
        self.unnamed: "set[str]" = set()
        #: Declared at the file's own level or in a named namespace.
        self.named: "set[str]" = set()
        #: The namespaces this file opens, by name.
        self.namespaces: "set[str]" = set()
        #: Each class defined here: its name, the token range of its body,
        #: the names of its bases.
        self.classes: "list[tuple[str, int, int, list[str]]]" = []
        #: Each member defined outside its class: the class, and the token
        #: range from its qualified name to the end of its body.
        self.outside: "list[tuple[str, int, int]]" = []
        #: Where each unnamed-namespace name was first declared, as an offset.
        self.where: "dict[str, int]" = {}
        self.read(0, len(self.tokens), False)

    def note(self, name: str, private: bool, at: int) -> None:
        if not name or name in _NOT_DECLARED or not (name[0].isalpha() or name[0] == "_"):
            return
        if private:
            self.unnamed.add(name)
            self.where.setdefault(name, at)
        else:
            self.named.add(name)

    def read(self, begin: int, end: int, private: bool) -> None:
        """The declarations between two token indexes, at namespace scope."""

        tokens = self.tokens
        at = begin
        while at < end:
            at = self.declaration(at, end, private)

    def class_body(self, name: str, opening: int, closing: int, bases: "list[str]") -> None:
        self.classes.append((name, opening, closing, bases))
        # And the classes nested in it, which hide names the same way.
        tokens = self.tokens
        at = opening + 1
        while at < closing:
            kind, piece, _offset = tokens[at]
            if kind == "word" and piece in _CLASS_KEYS:
                ahead = at + 1
                inner = ""
                if ahead < closing and tokens[ahead][0] == "word":
                    inner = tokens[ahead][1]
                    ahead += 1
                bases_inner: "list[str]" = []
                while ahead < closing and tokens[ahead][1] not in ("{", ";", "(", ")", "=", ",", "*", "&"):
                    if tokens[ahead][0] == "word" and tokens[ahead][1] not in _C_NOT_A_NAME:
                        bases_inner.append(tokens[ahead][1])
                    ahead += 1
                if ahead < closing and tokens[ahead][1] == "{" and inner:
                    shut = _close_of(tokens, ahead)
                    self.class_body(inner, ahead, shut, bases_inner)
                    at = shut + 1
                    continue
            at += 1

    def declaration(self, at: int, end: int, private: bool) -> int:
        """Read one declaration starting at token `at`; answer where the next is."""

        tokens = self.tokens
        start = at
        #: The words of the declarator being read, and whether a `::` stood
        #: in front of the last of them.
        words: "list[tuple[str, int, bool]]" = []
        seen_paren = False
        before_paren: "tuple[str, int, bool] | None" = None
        pointed: "str | None" = None
        operator = False
        value = False          # past an `=`: an initialiser, nothing declared
        declared_any = False
        type_words = 0

        def finish_declarator() -> None:
            nonlocal words, seen_paren, before_paren, pointed, value, declared_any
            name = None
            if operator:
                name = None
            elif pointed is not None:
                name = (pointed, 0, False)
            elif seen_paren and before_paren is not None:
                name = before_paren
            elif words:
                name = words[-1]
            # One word alone declares nothing: `FOO(x);` is a macro used, and
            # `int;` is nothing at all. The first declarator carries the type
            # in front of its name; the ones after a comma do not.
            enough = declared_any or type_words + len(words) >= 2
            if name is not None and not name[2] and enough and name[0] not in _NOT_DECLARED:
                self.note(name[0], private, name[1])
            declared_any = True
            words = []
            seen_paren = False
            before_paren = None
            pointed = None
            value = False

        first = tokens[at]
        # `namespace N {`, `namespace {`, `inline namespace N {`.
        probe = at
        if first[0] == "word" and first[1] == "inline" and probe + 1 < end and (
            tokens[probe + 1][1] == "namespace"
        ):
            probe += 1
        if tokens[probe][0] == "word" and tokens[probe][1] == "namespace":
            ahead = probe + 1
            names: "list[str]" = []
            while ahead < end and tokens[ahead][1] not in ("{", ";", "="):
                if tokens[ahead][0] == "word":
                    names.append(tokens[ahead][1])
                ahead += 1
            if ahead < end and tokens[ahead][1] == "{":
                shut = _close_of(tokens, ahead)
                self.namespaces.update(names)
                self.read(ahead + 1, min(shut, end), private or not names)
                return shut + 1
            # An alias: `namespace fs = std::filesystem;`.
            if names:
                self.namespaces.add(names[0])
            while ahead < end and tokens[ahead][1] != ";":
                ahead += 1
            return ahead + 1
        if first[0] == "word" and first[1] == "extern" and at + 2 < end and (
            tokens[at + 1][0] == "literal" and tokens[at + 2][1] == "{"
        ):
            shut = _close_of(tokens, at + 2)
            self.read(at + 3, min(shut, end), private)
            return shut + 1
        if first[0] == "word" and first[1] in ("using", "static_assert", "friend"):
            ahead = at + 1
            if first[1] == "using" and ahead + 1 < end and tokens[ahead][0] == "word" and (
                tokens[ahead + 1][1] == "="
            ):
                self.note(tokens[ahead][1], private, tokens[ahead][2])
            while ahead < end and tokens[ahead][1] != ";":
                if tokens[ahead][1] in "([{" and tokens[ahead][0] != "literal":
                    ahead = _close_of(tokens, ahead)
                ahead += 1
            return ahead + 1
        if first[1] == "}" or first[1] == ";":
            return at + 1
        if first[1] == "{":
            return _close_of(tokens, at) + 1

        while at < end:
            kind, piece, offset = tokens[at]
            if kind == "literal" or kind == "number":
                at += 1
                continue
            if piece == ";":
                finish_declarator()
                return at + 1
            if piece == "," and not value:
                finish_declarator()
                at += 1
                continue
            if piece == ",":
                finish_declarator()
                at += 1
                continue
            if value:
                if piece in "([{":
                    at = _close_of(tokens, at) + 1
                    continue
                at += 1
                continue
            if kind == "word" and piece == "template" and at + 1 < end and tokens[at + 1][1] == "<":
                at = _angle_close(tokens, at + 1) + 1
                continue
            if kind == "word" and piece == "operator":
                operator = True
                # What the operator is: everything up to its parameters.
                at += 1
                if at < end and tokens[at][1] == "(" and at + 1 < end and tokens[at + 1][1] == ")":
                    at += 2
                while at < end and tokens[at][1] not in ("(", ";", "{"):
                    at += 1
                continue
            if kind == "word" and piece in _CLASS_KEYS + ("enum",) and not seen_paren:
                ahead = at + 1
                scoped = False
                if piece == "enum" and ahead < end and tokens[ahead][1] in ("class", "struct"):
                    scoped = True
                    ahead += 1
                while ahead < end and tokens[ahead][1] == "[":
                    ahead = _close_of(tokens, ahead) + 1
                name = ""
                name_at = offset
                if ahead < end and tokens[ahead][0] == "word" and (
                    tokens[ahead][1] not in _C_NOT_A_NAME or tokens[ahead][1] == "final"
                ):
                    name = tokens[ahead][1]
                    name_at = tokens[ahead][2]
                    ahead += 1
                # Up to its body or its end: a base list, or `: int` on an enum.
                scan = ahead
                bases: "list[str]" = []
                if scan < end and tokens[scan][1] == "final":
                    scan += 1
                if scan < end and tokens[scan][1] == "<":
                    # A specialisation: `struct Box<int> {`.
                    scan = _angle_close(tokens, scan) + 1
                if scan < end and tokens[scan][1] == ":" :
                    scan += 1
                    while scan < end and tokens[scan][1] not in ("{", ";"):
                        if tokens[scan][1] == "<":
                            scan = _angle_close(tokens, scan) + 1
                            continue
                        if tokens[scan][0] == "word" and tokens[scan][1] not in _C_NOT_A_NAME:
                            bases.append(tokens[scan][1])
                        scan += 1
                if scan < end and tokens[scan][1] == "{":
                    shut = _close_of(tokens, scan)
                    if name:
                        self.note(name, private, name_at)
                    if piece == "enum":
                        if not scoped:
                            fresh = True
                            inner = scan + 1
                            while inner < shut:
                                if tokens[inner][1] in "([{" and tokens[inner][0] != "literal":
                                    inner = _close_of(tokens, inner) + 1
                                    continue
                                if fresh and tokens[inner][0] == "word":
                                    self.note(tokens[inner][1], private, tokens[inner][2])
                                fresh = tokens[inner][1] == ","
                                inner += 1
                    elif name:
                        self.class_body(name, scan, shut, bases)
                    at = shut + 1
                    type_words += 2
                    declared_any = False
                    continue
                if scan < end and tokens[scan][1] == ";" and name and not words and (
                    type_words == 0
                ):
                    # `struct Tag;` - declared, to be defined further on.
                    self.note(name, private, name_at)
                    return scan + 1
                # An elaborated type in front of a declarator: `struct Tag t;`.
                type_words += 2
                at = ahead
                continue
            if piece == "<" and (words or type_words) and not seen_paren:
                # A template's arguments in the type: `map<string, int> m;`.
                at = _angle_close(tokens, at) + 1
                continue
            if piece == "[" :
                at = _close_of(tokens, at) + 1
                continue
            if piece == "(":
                shut = _close_of(tokens, at)
                if not seen_paren:
                    seen_paren = True
                    before_paren = words[-1] if words else None
                    inside = tokens[at + 1: shut]
                    if inside and inside[0][1] in ("*", "&", "^"):
                        found = [one for one in inside if one[0] == "word" and one[1] not in _C_NOT_A_NAME]
                        if found and not (words and words[-1][0] not in _C_NOT_A_NAME and len(inside) > 1 and False):
                            pointed = found[0][1]
                at = shut + 1
                continue
            if piece == "{":
                shut = _close_of(tokens, at)
                if seen_paren and not operator and before_paren is not None:
                    # A function's body. One defined outside its class is
                    # that class's member, and hides what the class hides.
                    qualified = self.qualifier(before_paren)
                    if qualified is not None:
                        self.outside.append((qualified, start, shut))
                    finish_declarator()
                    return shut + 1
                if seen_paren:
                    finish_declarator()
                    return shut + 1
                # `Tag t{1};` - a value in braces.
                at = shut + 1
                continue
            if piece == "=":
                value = True
                at += 1
                continue
            if piece == ":" and seen_paren:
                # A constructor's initialisers, up to its body.
                ahead = at + 1
                while ahead < end and tokens[ahead][1] not in ("{", ";"):
                    if tokens[ahead][1] == "(":
                        ahead = _close_of(tokens, ahead)
                    elif tokens[ahead][0] == "word" and ahead + 1 < end and tokens[ahead + 1][1] == "{":
                        ahead = _close_of(tokens, ahead + 1)
                    ahead += 1
                at = ahead
                continue
            if kind == "word":
                qualified = at > start and tokens[at - 1][1] == "::"
                if piece in _C_NOT_A_NAME:
                    if piece not in ("const", "volatile", "constexpr", "static", "inline", "extern",
                                     "typedef", "mutable", "thread_local", "register", "virtual",
                                     "explicit", "typename", "noexcept", "override", "final",
                                     "consteval", "constinit", "friend", "restrict"):
                        type_words += 1
                    at += 1
                    continue
                if seen_paren:
                    at += 1
                    continue
                words.append((piece, offset, qualified))
                at += 1
                continue
            at += 1
        finish_declarator()
        return at

    def qualifier(self, name: "tuple[str, int, bool]") -> "str | None":
        """The class a qualified name is a member of: `Q` in `Q::name`."""

        if not name[2]:
            return None
        text = self.text
        ahead = text[: name[1]].rstrip()
        if ahead.endswith("~"):
            ahead = ahead[:-1].rstrip()
        if not ahead.endswith("::"):
            return None
        found = re.search(r"([A-Za-z_]\w*)\s*(?:<[^<>;{}]*>\s*)?$", ahead[:-2].rstrip())
        return found.group(1) if found is not None else None

    def members(self) -> "dict[str, tuple[set[str], list[str]]]":
        """What each class defined here declares as members, and its bases."""

        tokens = self.tokens
        found: "dict[str, tuple[set[str], list[str]]]" = {}
        for name, opening, closing, bases in self.classes:
            held: "set[str]" = set()
            at = opening + 1
            while at < closing:
                kind, piece, _offset = tokens[at]
                if kind != "literal" and piece in "({":
                    # A method's parameters and its body declare no members;
                    # a nested class's body declares its own.
                    at = _close_of(tokens, at) + 1
                    continue
                if kind == "word" and piece not in _C_NOT_A_NAME:
                    after = tokens[at + 1][1] if at + 1 < closing else ";"
                    before = tokens[at - 1]
                    if after in (";", "=", "(", "[", ",", "{", ":") and (
                        before[0] == "word" or before[1] in ("*", "&", ">", ",")
                    ) and before[1] not in ("return", "::", ".", "->", "case", "goto"):
                        held.add(piece)
                at += 1
            entry = found.setdefault(name, (set(), []))
            entry[0].update(held)
            entry[1].extend(base for base in bases if base not in entry[1])
        return found


def unnamed_kept_apart(
    texts: "list[str]", shared: "list[str] | None" = None
) -> "list[str]":
    """Give what each file's unnamed namespaces declare a spelling of its own.

    `namespace { int counter; int bump(); struct Tag { ... }; }` is how C++
    keeps a name to one file, and three files may each have one. Joined into
    one unit they are one name declared three times - and three structs of
    one name with three layouts. So a name one file declares in an unnamed
    namespace, and another file declares at all, is respelled in the file
    that keeps it: its declaration, and every use of it there.

    Not where the name is something else: a member reached through `.` or
    `->`, a name qualified by a class or by a namespace this file does not
    open, and a bare name inside a class that has a member of that name -
    there C++ finds the member first. `shared` is the text of the headers
    the files include, read for what their classes declare.
    """

    if len(texts) < 2:
        return texts
    read = [_Scopes(text) for text in texts]
    declared = [(one.unnamed, one.unnamed | one.named) for one in read]
    #: What every class any of these files can see declares, with its bases.
    known: "dict[str, tuple[set[str], list[str]]]" = {}
    for text in shared or ():
        try:
            for name, (held, bases) in _Scopes(text).members().items():
                entry = known.setdefault(name, (set(), []))
                entry[0].update(held)
                entry[1].extend(bases)
        except (IndexError, RecursionError):
            continue
    made: "list[str]" = []
    for index, text in enumerate(texts):
        one = read[index]
        elsewhere: "set[str]" = set()
        for other, (_private, every) in enumerate(declared):
            if other != index:
                elsewhere |= every
        meeting = one.unnamed & elsewhere
        if not meeting:
            made.append(text)
            continue
        both = sorted(meeting & one.named)
        if both:
            name = both[0]
            raise KeptApartRefused(
                index,
                text.count("\n", 0, one.where.get(name, 0)) + 1,
                f"{name!r} is declared here in an unnamed namespace and "
                f"outside it as well, and another file of this program "
                f"declares a {name!r} too. py2bin compiles the files as one "
                f"unit and gives a file's own names a spelling of their own "
                f"to keep them apart - which it can only do for a name that "
                f"means one thing in its file. Rename one",
            )
        mine = one.members()
        classes: "dict[str, tuple[set[str], list[str]]]" = {
            name: (set(held), list(bases)) for name, (held, bases) in known.items()
        }
        for name, (held, bases) in mine.items():
            entry = classes.setdefault(name, (set(), []))
            entry[0].update(held)
            entry[1].extend(bases)

        def has_member(owner: str, name: str) -> bool:
            seen: "set[str]" = set()
            waiting = [owner]
            while waiting:
                current = waiting.pop()
                if current in seen or current not in classes:
                    continue
                seen.add(current)
                if name in classes[current][0]:
                    return True
                waiting.extend(classes[current][1])
            return False

        tokens = one.tokens
        #: Token ranges in which a class's members are found first.
        regions: "list[tuple[int, int, str]]" = [
            (opening, closing, name) for name, opening, closing, _bases in one.classes
        ] + [(start, end, owner) for owner, start, end in one.outside]
        edits: "list[tuple[int, int]]" = []
        for at, (kind, piece, offset) in enumerate(tokens):
            if kind != "word" or piece not in meeting:
                continue
            before = tokens[at - 1][1] if at else ""
            if before in (".", "->"):
                continue
            if before == "::":
                qualifier = tokens[at - 2] if at >= 2 else ("", "", 0)
                if qualifier[0] == "word" and qualifier[1] not in one.namespaces:
                    continue
                if qualifier[1] == ">":
                    continue
            # `::bump()` and `lib::bump()` name the one at namespace scope
            # whatever class they are written in: a method `bump` that calls
            # `::bump()` was left calling itself, and ran until the stack
            # was gone.
            if before != "::" and any(
                begin <= at <= end and owner != piece and has_member(owner, piece)
                for begin, end, owner in regions
            ):
                continue
            edits.append((offset, offset + len(piece)))
        # And inside directives: a macro of this file that names one of them
        # names the same thing.
        for kind, piece, offset in _c_tokens(text):
            if kind == "directive:word" and piece in meeting:
                edits.append((offset, offset + len(piece)))
        out: "list[str]" = []
        last = 0
        for begin, finish in sorted(edits):
            out.append(text[last:finish])
            out.append(f"__py2bin_file{index + 1}")
            last = finish
        out.append(text[last:])
        made.append("".join(out))
    return made
