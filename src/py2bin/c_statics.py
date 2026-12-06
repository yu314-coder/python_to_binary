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
