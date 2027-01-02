"""py2bin's C compiler: C source text straight to py2bin's native IR.

This module is a real (small) C compiler written in pure Python. It lexes and
parses C, builds a typed syntax tree of its own, applies C's integer promotions
and conversions, and emits py2bin's native IR -- which the handwritten ARM64 and
x86-64 encoders turn into machine code. The directives are run first by
:mod:`py2bin.c_preprocessor`, which is py2bin's own, so no external compiler,
assembler, linker, preprocessor or toolchain is involved, and no process is
ever started.

It deliberately does NOT reuse Python's ``ast`` module. An earlier bridge did,
and C's semantics kept leaking away: a C ``for`` acquired Python ``range``
behaviour, and nothing in a Python tree can express a narrow integer type, the
address of a local, or ``goto``. C gets its own front end here, and the pieces
of C that cannot yet be compiled correctly are rejected with a file:line:column
error instead of being approximated.

What is implemented
-------------------
* the integer type zoo -- ``char``/``short``/``int``/``long``/``long long`` and
  their unsigned forms, plus the ``<stdint.h>`` fixed-width names -- with C's
  integer promotions, usual arithmetic conversions, and exact truncation and
  sign/zero extension on every assignment, cast and narrow-typed operation;
* ``float`` and ``double``: decimal and hexadecimal floating constants,
  arithmetic, IEEE comparisons (including the unordered case NaN produces),
  the usual arithmetic conversions between the integer and floating types, and
  conversions in both directions -- with ``float`` objects really four bytes
  wide. Each operation on two ``float``s is worked out in double precision and
  rounded to ``float``, which is the answer the ``float`` operation has. A floating argument or result crosses a call as its
  IEEE bit pattern in an integer register; that ABI is py2bin's own and never
  meets a platform C function. ``long double`` is a type of its own with the
  format of ``double``, which ``<float.h>`` states;
* real memory: local arrays (including multi-dimensional), ``&x``, ``*p``,
  pointer arithmetic, and ``a[i]``, all with loads and stores at the right
  width;
* casts between integer types, between pointer types, and between the two, and
  ``sizeof`` for every complete type;
* the full expression grammar: ``++``/``--`` (prefix and postfix), the comma
  operator, ``?:``, short-circuit ``&&``/``||``, compound assignment, and
  signed/unsigned division and remainder;
* statements: ``if``/``else``, ``while``, ``do``/``while``, ``for``,
  ``switch``/``case``/``default`` with fallthrough, ``break``, ``continue``,
  ``goto`` with labels, and ``return``;
* functions, called through a real machine call ABI on the targets whose
  encoder implements one (see ``CALL_CAPABLE_TARGETS``): each call gets its own
  stack frame with a saved link register, so **recursion works** -- direct,
  deep, and mutual. On the remaining targets the call ABI is not implemented,
  so a call is still inlined at its site and recursion is rejected there rather
  than miscompiled;
* function pointers, on the same targets: C's real declarator grammar, so
  ``int (*p)(int)``, ``int (*ops[3])(void)`` and ``int *(*f)(char *)`` all read
  the way C says they do; a function designator decaying to a pointer; ``&f``;
  ``(*p)(x)``; casts naming a function-pointer type; and a genuine indirect
  machine call. The called expression is evaluated exactly once and BEFORE the
  arguments. A function type must state its parameters -- C's empty ``()``
  leaves them unspecified, and py2bin will not emit a call it cannot check;
* file-scope objects -- objects with static storage duration -- on the targets
  whose encoder establishes the static block (see ``STATIC_CAPABLE_TARGETS``).
  They live in one contiguous zero-filled block that outlives every frame, so
  the same object really is the same object in ``main`` and in everything
  ``main`` calls. ``static`` at file scope is accepted (it limits a linkage a
  single translation unit cannot escape). An initializer must be a constant
  expression, which is what C requires of static storage: arithmetic constants
  and address constants such as ``&x``, an array name, or a string literal;
* ``printf`` with real runtime formatting, and the vetted ``extern`` adapter
  ABI that lets compiled C drive an embedded CPython;
* the directives, which :mod:`py2bin.c_preprocessor` has already run by the
  time anything here sees a token: macros with ``#`` and ``##``, ``#include``,
  and the conditional family. That module documents exactly what it accepts.

What is rejected
----------------
A variadic function *type* (a pointer to one), a
function type with an unspecified ``()`` parameter list, a function whose own
declarator is not the plain ``TYPE *... name(params)`` (write a typedef for the
result type), ``extern`` objects (py2bin compiles one translation unit and has
no linker), more than eight arguments to a function (py2bin passes
arguments only in registers), and recursion, function pointers or file-scope
objects on the targets that have no call ABI or static block yet.
"""

from __future__ import annotations

import dataclasses
import fractions
import math
import re
import struct

from .native.frontend import _CABI_RESULT_WIDTH
# The C front end may call more than a Python program may: a Windows API
# function is an import the loader binds, and has no CPython shim because it
# could not have one anywhere else. See `C_EXTERN_SYMBOLS`.
from .native.frontend import C_EXTERN_RESULTS as _CABI_RESULTS
from .native.frontend import C_EXTERN_SYMBOLS as _CABI_SYMBOLS
from .cabi_tables import of_the_system
from .native.compiler import CALL_CAPABLE_TARGETS
from .native.ir import (
    MAXIMUM_STACK_SLOTS,
    BitsFloat,
    Call as IRCall,
    EntryArguments,
    CStringConstant,
    Exit,
    ExitValue,
    ExternCall,
    FloatBinary,
    FloatBits,
    FloatCompare,
    FloatConstant,
    FloatExpression,
    FloatLoad,
    FloatStore,
    FloatToInt,
    FloatUnary,
    Function as IRFunction,
    FunctionAddress,
    GlobalAddress,
    FileCall,
    AtomicAdd,
    AtomicCompare,
    AtomicSwap,
    HeapInit,
    HeapLoad,
    HeapStore,
    IndirectCall,
    IntBinary,
    IntCompare,
    IntConstant,
    IntExpression,
    IntLoad,
    IntToFloat,
    IntUnary,
    Jump,
    JumpIfFalse,
    Label,
    LongJump,
    Module,
    Operation,
    SetJump,
    SetStackPointer,
    StackPointer,
    Return as IRReturn,
    SlotAddress,
    Store,
    Write,
    WriteRuntime,
)


#: Targets whose encoder can hand back the address of a string literal. Each
#: places the bytes after the code and reaches them with a PC-relative
#: reference; the back ends not named here have nowhere to put them yet.
#: The targets whose writers place a string literal's bytes where a pointer
#: to them can be formed. On ARM64 the encoder appends them to the code image
#: itself and reaches them PC-relatively, so the writer needs to do nothing -
#: which is why the two ARM64 targets can be here without further work.
_STRING_VALUE_TARGETS = frozenset(
    {
        "darwin-arm64",
        "darwin-x86_64",
        "windows-x86_64",
        "windows-arm64",
        "linux-arm64",
        "linux-x86_64",
    }
)


class CCompileError(ValueError):
    """A source-located rejection from py2bin's C compiler."""

    def __init__(self, filename: str, line: int, column: int, message: str):
        self.filename = filename
        self.line = line
        self.column = column
        self.message = message
        super().__init__(f"{filename}:{line}:{column}: {message}")


# --- tokens ------------------------------------------------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class Token:
    kind: str  # "identifier" | "integer" | "string" | "symbol" | "eof"
    value: object
    line: int
    column: int
    # Integer literals carry the type their suffix, base and value demand: C
    # gives a hexadecimal or octal constant an unsigned type when it no longer
    # fits a signed one, but a plain decimal constant never gets one.
    suffix: str = ""
    radix: int = 10
    # The file the token was really written in, which is not the file being
    # compiled once #include has brought another one in.
    origin: str = ""
    # For a string or character literal, its prefix: "", "u8", "L", "u", "U".
    # The plain and u8 kinds carry bytes; the rest carry code points, because
    # what a code unit is depends on the target.
    encoding: str = ""


_OPERATORS = (
    "<<=",
    ">>=",
    "...",
    "->",
    "++",
    "--",
    "<<",
    ">>",
    "<=",
    ">=",
    "==",
    "!=",
    "&&",
    "||",
    "+=",
    "-=",
    "*=",
    "/=",
    "%=",
    "&=",
    "|=",
    "^=",
)
_PUNCTUATION = set("{}[]();,?:=+-*/%~!<>&|^.")

_SIMPLE_ESCAPES = {
    "\\": 0x5C,
    "'": 0x27,
    '"': 0x22,
    "?": 0x3F,
    "a": 0x07,
    "b": 0x08,
    "f": 0x0C,
    "n": 0x0A,
    "r": 0x0D,
    "t": 0x09,
    "v": 0x0B,
}


def _nearest_float(text: str, value: float) -> float:
    """The number ``text`` spells as a binary32, rounded once.

    ``value`` is that number as a double already. Where the double fell
    halfway between two floats and the number did not, the number says which.
    """

    nearest = struct.unpack("<f", struct.pack("<f", value))[0]
    halfway = int.from_bytes(struct.pack("<d", value), "little") & 0x1FFFFFFF == 0x10000000
    if halfway and not text[:2].lower() == "0x":
        meant = fractions.Fraction(text)
        if meant != fractions.Fraction(value):
            value = math.nextafter(value, math.inf if meant > value else -math.inf)
            nearest = struct.unpack("<f", struct.pack("<f", value))[0]
    return nearest


class Lexer:
    """C's tokens, from text that the preprocessor has already been over.

    ``line`` and ``column`` may be set before lexing starts, which is how the
    preprocessor converts one preprocessing token at a time and still reports
    the position it was written at.
    """

    def __init__(self, source: str, filename: str):
        self.source = source
        self.filename = filename
        self.index = 0
        self.line = 1
        self.column = 1

    def error(self, message: str, line: int | None = None, column: int | None = None):
        raise CCompileError(
            self.filename,
            self.line if line is None else line,
            self.column if column is None else column,
            message,
        )

    def advance(self) -> str:
        character = self.source[self.index]
        self.index += 1
        if character == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        return character

    def startswith(self, text: str) -> bool:
        return self.source.startswith(text, self.index)

    def skip_layout(self) -> None:
        while self.index < len(self.source):
            character = self.source[self.index]
            if character.isspace():
                self.advance()
                continue
            if self.startswith("//"):
                while self.index < len(self.source) and self.source[self.index] != "\n":
                    self.advance()
                continue
            if self.startswith("/*"):
                line, column = self.line, self.column
                self.advance()
                self.advance()
                while self.index < len(self.source) and not self.startswith("*/"):
                    self.advance()
                if self.index >= len(self.source):
                    self.error("unterminated block comment", line, column)
                self.advance()
                self.advance()
                continue
            if character == "#":
                # The preprocessor consumes every directive before this lexer
                # runs, so a '#' that reaches here is one it left behind.
                self.error(
                    "'#' is a preprocessing operator and means nothing in C; it "
                    "is only valid at the start of a directive or inside a #define"
                )
            return

    def escape(self, quote: str) -> "tuple[int, bool]":
        """Consume one character or escape and say what it is.

        Returns the value and whether it is a *byte*. The distinction is the
        whole of what C says here: `\\xFF` names the byte 0xFF whatever the
        literal's kind, while `é` written in the source names a character,
        and what that becomes depends on the kind - three bytes in a plain
        literal, one code unit in a wide one. Conflating them made a source
        character above 127 unrepresentable and refused the literal.
        """

        character = self.advance()
        if character != "\\":
            return ord(character), False
        if self.index >= len(self.source):
            self.error("unterminated escape sequence")
        escaped = self.advance()
        if escaped in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[escaped], True
        if escaped in "uU":
            # A universal character name: `\\u00e9` is the character, not a
            # byte, so it encodes the same way one written in the source does.
            width = 4 if escaped == "u" else 8
            digits = ""
            while len(digits) < width and self.index < len(self.source) and (
                self.source[self.index] in "0123456789abcdefABCDEF"
            ):
                digits += self.advance()
            if len(digits) != width:
                self.error(f"\\{escaped} needs exactly {width} hexadecimal digits")
            value = int(digits, 16)
            if value > 0x10FFFF or 0xD800 <= value <= 0xDFFF:
                self.error(f"\\{escaped}{digits} is not a character")
            return value, False
        if escaped == "x":
            digits = ""
            while self.index < len(self.source) and self.source[self.index] in (
                "0123456789abcdefABCDEF"
            ):
                digits += self.advance()
            if not digits:
                self.error("\\x needs at least one hexadecimal digit")
            value = int(digits, 16)
            if value > 0xFF:
                self.error("\\x escape does not fit in one byte")
            return value, True
        if escaped in "01234567":
            digits = escaped
            while len(digits) < 3 and self.index < len(self.source) and (
                self.source[self.index] in "01234567"
            ):
                digits += self.advance()
            value = int(digits, 8)
            if value > 0xFF:
                self.error("octal escape does not fit in one byte")
            return value, True
        self.error(f"unsupported escape sequence \\{escaped} in a {quote} literal")

    def digits(self, allowed: str) -> int:
        """Consume a run of ``allowed`` characters and report how many."""

        seen = 0
        while self.index < len(self.source) and self.source[self.index] in allowed:
            self.advance()
            seen += 1
        return seen

    def floating(self, start: int, line: int, column: int, *, hexadecimal: bool) -> Token:
        """Finish scanning a floating constant that began at ``start``.

        C's grammar is followed exactly: a decimal constant needs either a
        period or an exponent, a hexadecimal one always needs its ``p``
        exponent, and the suffix selects the type. The value itself is produced
        by Python's own correctly-rounded decimal-to-binary64 conversion, so a
        literal is the nearest double to what was written rather than the
        result of a hand-rolled parse.
        """

        allowed = "0123456789abcdefABCDEF" if hexadecimal else "0123456789"
        if self.index < len(self.source) and self.source[self.index] == ".":
            self.advance()
            self.digits(allowed)
        markers = "pP" if hexadecimal else "eE"
        if self.index < len(self.source) and self.source[self.index] in markers:
            self.advance()
            if self.index < len(self.source) and self.source[self.index] in "+-":
                self.advance()
            if not self.digits("0123456789"):
                self.error("this floating constant's exponent has no digits", line, column)
        elif hexadecimal:
            self.error(
                "a hexadecimal floating constant needs a binary exponent, as in "
                "0x1.8p3",
                line,
                column,
            )
        text = self.source[start : self.index]
        suffix = ""
        if self.index < len(self.source) and self.source[self.index] in "fFlL":
            suffix = self.advance().lower()
        if self.index < len(self.source) and (
            self.source[self.index].isalnum() or self.source[self.index] == "_"
        ):
            self.error("unsupported floating literal suffix", line, column)
        try:
            value = float.fromhex(text) if hexadecimal else float(text)
        except (ValueError, OverflowError):
            self.error(f"{text!r} is not a valid floating constant", line, column)
        if suffix == "f":
            try:
                value = _nearest_float(text, value)
            except OverflowError:
                value = float("inf")
        if value in (float("inf"), float("-inf")):
            self.error(
                f"the floating constant {text!r} overflows the type it is written "
                "with; C leaves that undefined, so py2bin refuses it",
                line,
                column,
            )
        return Token("float", value, line, column, suffix)

    def number(self) -> Token:
        line, column = self.line, self.column
        start = self.index
        radix = 10
        if self.startswith("0x") or self.startswith("0X"):
            radix = 16
            self.advance()
            self.advance()
            digits = self.index
            while self.index < len(self.source) and self.source[self.index] in (
                "0123456789abcdefABCDEF"
            ):
                self.advance()
            if self.index < len(self.source) and self.source[self.index] in ".pP":
                return self.floating(start, line, column, hexadecimal=True)
            if self.index == digits:
                self.error("hexadecimal integer needs at least one digit", line, column)
            value = int(self.source[start : self.index], 16)
        elif self.startswith("0b") or self.startswith("0B"):
            # C23's binary constant, and GCC's and Clang's long before it - the
            # spelling C++14 gave the same thing, which is how one reaches
            # here. Typed as a hexadecimal one is: the first of int, unsigned
            # int, long and the rest that holds it.
            radix = 2
            self.advance()
            self.advance()
            digits = self.index
            while self.index < len(self.source) and self.source[self.index] in "01":
                self.advance()
            if self.index == digits:
                self.error("binary integer needs at least one digit", line, column)
            value = int(self.source[digits : self.index], 2)
        else:
            while self.index < len(self.source) and self.source[self.index].isdigit():
                self.advance()
            text = self.source[start : self.index]
            if self.index < len(self.source) and self.source[self.index] in ".eE":
                if self.source[self.index] == "." or (
                    self.index + 1 < len(self.source)
                    and (
                        self.source[self.index + 1].isdigit()
                        or self.source[self.index + 1] in "+-"
                    )
                ):
                    return self.floating(start, line, column, hexadecimal=False)
            if text.startswith("0") and len(text) > 1:
                radix = 8
                if any(digit not in "01234567" for digit in text):
                    self.error(
                        f"{text!r} starts with 0, so C reads it as octal, but it "
                        "has a digit that is not octal",
                        line,
                        column,
                    )
                value = int(text, 8)
            else:
                value = int(text)
        suffix = ""
        while self.index < len(self.source) and self.source[self.index] in "uUlL":
            suffix += self.advance().lower()
        if self.index < len(self.source) and (
            self.source[self.index].isalnum() or self.source[self.index] == "_"
        ):
            self.error("unsupported integer literal suffix", line, column)
        if suffix.replace("u", "", 1).count("u") or suffix.count("l") > 2:
            self.error("unsupported integer literal suffix", line, column)
        return Token("integer", value, line, column, suffix, radix)

    def character(self, kind: str = "") -> Token:
        # The prefix has already been read - it lexed as an identifier, which
        # is what a prefix looks like until the quote after it says otherwise.
        line, column = self.line, self.column
        self.advance()  # opening quote
        if self.index < len(self.source) and self.source[self.index] == "'":
            self.error("empty character constant", line, column)
        value, is_byte = self.escape("character")
        if self.index < len(self.source) and self.source[self.index] != "'":
            return self.several_characters(value, is_byte, kind, line, column)
        if self.index >= len(self.source) or self.advance() != "'":
            self.error("unterminated character constant", line, column)
        if kind:
            # A wide character constant is the code point, not a byte, and it
            # is not sign-adjusted: `L'\u00e9'` is 233 and not -23.
            if kind == "u" and value > 0xFFFF:
                self.error(
                    "u'...' holds one UTF-16 code unit, and this character "
                    "does not fit in one; write U'...'",
                    line,
                    column,
                )
            return Token("integer", value, line, column, "", 10, "", kind)
        if not is_byte and value > 0x7F:
            self.error(
                "a character constant holds one byte; write it as a wide one "
                "(L'x', u'x' or U'x') or put it in a string, where it is UTF-8",
                line,
                column,
            )
        # A character constant has type int in C, and a plain 'char' is signed
        # in this dialect, so \xFF is -1 exactly as it is on Apple's ABI.
        if value >= 0x80:
            value -= 0x100
        return Token("integer", value, line, column, "")

    def several_characters(
        self, first: int, is_byte: bool, kind: str, line: int, column: int
    ) -> Token:
        """`'MJPG'` - a character constant holding more than one character.

        C says the value is implementation-defined and leaves it there, so
        what it means is whatever the compilers agree on: each character goes
        into the next byte down, the low four are what is kept, and the type
        is `int`. GCC, clang and MSVC all do that, which is why a four
        character code written this way is the same number everywhere and why
        a platform header is willing to write one - a media set names its
        formats with nothing else.

        A wide one is refused rather than guessed at: what a compiler puts in
        a `wchar_t` here is neither agreed nor written down.
        """

        if kind:
            self.error(
                f"{kind}'...' holds one character, and this has more than one",
                line,
                column,
            )
        value = 0
        held = [(first, is_byte)]
        while self.index < len(self.source) and self.source[self.index] != "'":
            held.append(self.escape("character"))
        if self.index >= len(self.source):
            self.error("unterminated character constant", line, column)
        self.advance()  # closing quote
        for character, was_byte in held:
            if not was_byte and character > 0x7F:
                self.error(
                    "a character constant is bytes, and this character is not "
                    "one; put it in a string, where it is UTF-8",
                    line,
                    column,
                )
            value = ((value << 8) | (character & 0xFF)) & 0xFFFFFFFF
        if value >= 1 << 31:
            value -= 1 << 32
        return Token("integer", value, line, column, "")

    def string(self, kind: str = "") -> Token:
        """One string literal, of whichever kind its prefix asked for.

        A plain or `u8` literal is bytes; the others are code units, which
        cannot be encoded until the target is known - `wchar_t` is two bytes
        on Windows and four elsewhere - so they are carried as code points
        and encoded where that is known.
        """

        # As in `character`, the prefix has already been read.
        line, column = self.line, self.column
        self.advance()  # opening quote
        points: list[int] = []
        data = bytearray()
        while True:
            if self.index >= len(self.source):
                self.error("unterminated string literal", line, column)
            if self.source[self.index] == '"':
                self.advance()
                break
            if self.source[self.index] == "\n":
                self.error("newline in string literal", line, column)
            value, is_byte = self.escape("string")
            if kind in ("", "u8"):
                # A byte goes in as it is; a character goes in as the UTF-8 it
                # is written as, which is what the source file already held.
                data.extend(
                    bytes([value]) if is_byte else chr(value).encode("utf-8")
                )
                continue
            points.append(value)
        if kind in ("", "u8"):
            return Token("string", bytes(data), line, column, "", 10, "", kind)
        return Token("string", tuple(points), line, column, "", 10, "", kind)

    def tokens(self) -> list[Token]:
        result: list[Token] = []
        while True:
            self.skip_layout()
            if self.index >= len(self.source):
                result.append(Token("eof", "", self.line, self.column))
                return result
            character = self.source[self.index]
            line, column = self.line, self.column
            if character.isalpha() or character == "_":
                start = self.index
                while self.index < len(self.source) and (
                    self.source[self.index].isalnum() or self.source[self.index] == "_"
                ):
                    self.advance()
                name = self.source[start : self.index]
                if name in {"L", "u8", "u", "U"} and self.index < len(self.source) and (
                    self.source[self.index] in "'\""
                ):
                    if self.source[self.index] == '"':
                        result.append(self.string(name))
                    else:
                        if name == "u8":
                            self.error(
                                "u8 character constants are C23; write the "
                                "character in a u8 string, which is UTF-8",
                                line,
                                column,
                            )
                        result.append(self.character(name))
                    continue
                result.append(Token("identifier", name, line, column))
                continue
            if character.isdigit():
                result.append(self.number())
                continue
            if (
                character == "."
                and self.index + 1 < len(self.source)
                and self.source[self.index + 1].isdigit()
            ):
                # C lets a floating constant start with its period, as in '.5'.
                result.append(self.floating(self.index, line, column, hexadecimal=False))
                continue
            if character == "'":
                result.append(self.character())
                continue
            if character == '"':
                result.append(self.string())
                continue
            operator = next(
                (candidate for candidate in _OPERATORS if self.startswith(candidate)),
                None,
            )
            if operator is not None:
                for _ in operator:
                    self.advance()
                result.append(Token("symbol", operator, line, column))
                continue
            if character in _PUNCTUATION:
                self.advance()
                result.append(Token("symbol", character, line, column))
                continue
            self.error(f"unsupported character {character!r}")


# --- the C type system -------------------------------------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class VoidType:
    def __str__(self) -> str:
        return "void"


@dataclasses.dataclass(frozen=True, slots=True)
class IntegerType:
    name: str
    size: int
    signed: bool
    rank: int

    def __str__(self) -> str:
        return self.name


@dataclasses.dataclass(frozen=True, slots=True)
class FloatingType:
    """``float`` or ``double``, both held in IEEE-754 binary64 registers.

    py2bin's C works out each operation in double precision and rounds the
    answer of one on two ``float``s to ``float`` there and then. That is the
    ``float`` operation's own answer, since a double has more than twice its
    digits, and it lets one register file serve both types.
    ``size`` is still the real storage size, so a ``float`` object occupies four
    bytes in memory and a ``float`` array indexes by four.
    """

    name: str
    size: int
    rank: int

    def __str__(self) -> str:
        return self.name


@dataclasses.dataclass(frozen=True, slots=True)
class PointerType:
    target: "CType"

    def __str__(self) -> str:
        if isinstance(self.target, FunctionType):
            # C writes a pointer to a function with the star inside the
            # parentheses, and a diagnostic that says 'int (*)(int)' is one a
            # reader can paste straight back into the program.
            inside = ", ".join(str(item) for item in self.target.parameters) or "void"
            return f"{self.target.result} (*)({inside})"
        return f"{self.target} *"


@dataclasses.dataclass(frozen=True, slots=True)
class ArrayType:
    element: "CType"
    count: int | None

    def __str__(self) -> str:
        return f"{self.element}[{'' if self.count is None else self.count}]"


@dataclasses.dataclass(frozen=True, slots=True, eq=False)
class VariableArrayType(ArrayType):
    """An array whose length is worked out as the program runs (C11 6.7.6.2).

    ``count`` is None, so everything that asks for a size it can know while
    compiling is told there is none; ``length`` is the expression the
    declarator wrote, or a number where only an inner bound varies -
    ``int a[3][n]``. Two of these are never equal: each declarator is its own
    type, with its own length, and what they share is settled by
    :func:`compatible`.
    """

    length: object = None

    def __str__(self) -> str:
        return f"{self.element}[*]"


def varies(ctype: "CType") -> bool:
    """Whether an array type's size is only known as the program runs."""

    while isinstance(ctype, ArrayType):
        if isinstance(ctype, VariableArrayType):
            return True
        ctype = ctype.element
    return False


def _arrays_agree(left: "CType", right: "CType") -> bool:
    """Two array types one of which varies, whose elements are compatible.

    C makes them compatible and leaves a difference in length undefined
    (C11 6.7.6.2p6), which is all a compiler can do about a length it does
    not have.
    """

    if not (isinstance(left, ArrayType) and isinstance(right, ArrayType)):
        return False
    if not (varies(left) or varies(right)):
        return False
    if left.element == right.element:
        return True
    return _arrays_agree(left.element, right.element)


def _agree(left: "CType", right: "CType") -> bool:
    """`left == right`, with pointers to arrays that vary taken as agreeing."""

    if left == right:
        return True
    if isinstance(left, PointerType) and isinstance(right, PointerType):
        return _arrays_agree(left.target, right.target) or _agree(
            left.target, right.target
        )
    return False


@dataclasses.dataclass(frozen=True, slots=True)
class FunctionType:
    """A function type: what ``f`` names, and what a function pointer points at.

    C never lets a value have this type -- a function designator immediately
    becomes a pointer to the function everywhere but ``sizeof`` and ``&`` -- so
    it has no size and no alignment here either. ``parameters`` is the full
    prototype: py2bin does not accept the unprototyped ``()`` form in a function
    type, because the calls it would then have to emit could not be checked.
    """

    result: "CType"
    parameters: tuple["CType", ...]
    #: The calling convention the declaration names, where it names one.
    #: `HRESULT (__stdcall *remove)(IThing *, EventRegistrationToken)` is how
    #: a Windows header writes a method of an interface a DLL implements, and
    #: what is on the other side of that pointer was compiled by somebody
    #: else. Not part of the type's identity: x64 has one convention, and C
    #: compares two such types as the same type.
    convention: "str | None" = dataclasses.field(default=None, compare=False)

    def __str__(self) -> str:
        inside = ", ".join(str(item) for item in self.parameters) or "void"
        return f"{self.result} ({inside})"


#: What an unnamed bitfield is called, so the passes that walk members can
#: tell padding from something a program can write to.
#: What an anonymous struct or union member is called while it is laid out.
#: It has no name in the program, so this cannot collide with one; `member`
#: looks through anything called this.
_ANONYMOUS_MEMBER = "\x00anonymous"

#: What a parameter with no name is called while the frame is laid out. Not
#: a name a program can write, so nothing can reach it by accident.
_UNNAMED_PARAMETER = "\x00parameter"

_UNNAMED_BITFIELD = "__py2bin_pad_"

#: What `#pragma pack` reaches the parser as. The preprocessor emits it: a
#: directive is not a token, and this is the only channel between the two.
_PACK_MARKER = "__py2bin_pragma_pack"

#: What `#pragma py2bin owning NAME COPY ASSIGN` reaches the parser as:
#: `struct NAME` is a class whose objects are copied by code of their own - a
#: copy constructor, an assignment, a table pointer that has to be its own
#: class's - and a copy of its bytes is not a copy of one. COPY builds an
#: object from another and ASSIGN copies one over an object already built,
#: each taking the two addresses. Written by the C++ translator, which is the
#: only thing that knows; see `Lowerer.copied_by_code`.
_OWNING_MARKER = "__py2bin_pragma_owning"

#: What `#pragma py2bin builds NAME CTOR` reaches the parser as: CTOR is the
#: constructor that builds a `struct NAME` from nothing, taking its address.
#: Written by the C++ translator for `__py2bin_default_into`.
_BUILDS_MARKER = "__py2bin_pragma_builds"

#: What `#pragma py2bin spares NAME` reaches the parser as: a class derived
#: from `struct NAME` may stand in the padding at its end, as C++ has it for
#: a class C could not have written. See `StructType.kept`.
_SPARES_MARKER = "__py2bin_pragma_spares"

#: What `#pragma py2bin moves NAME MOVE ASSIGN SURE PARAMETER` reaches the
#: parser as: an object of `struct NAME` can be taken from rather than copied.
#: MOVE builds one out of another and ASSIGN moves one over another, each
#: taking the two addresses as the copies do. SURE is `sure` where the move
#: is one that cannot throw, which is what a container growing asks before it
#: moves what it holds. PARAMETER builds a parameter from what the caller
#: handed over - see `Lowerer.handed_to_take`.
_MOVES_MARKER = "__py2bin_pragma_moves"

#: The operations a container builds its elements with: one from another left
#: as it was, out of another, out of another where that cannot throw, and
#: over one that is already there.
_BUILT_FROM_ANOTHER = {
    "__py2bin_copy_into": "copy",
    "__py2bin_move_into": "move",
    "__py2bin_relocate_into": "relocate",
    "__py2bin_assign_by_move": "move over",
    # The same, where the class's own copy or move may leave by an exception
    # and the translator tests for one after: see `cpp_unwinding`.
    "__py2bin_copy_or_throw": "copy",
    "__py2bin_move_or_throw": "move",
    "__py2bin_relocate_or_throw": "relocate",
}

#: And one from nothing, under both its names.
_BUILT_FROM_NOTHING = ("__py2bin_default_into", "__py2bin_default_or_throw")

#: How the translator names what it gives a name to itself, and a parameter
#: whose object the function builds from the address it is handed.
_A_TEMPORARY = "__py2bin_"
_HANDED_BY_VALUE = "__by_value_"

#: And the number it makes where a reference is handed one that has no name.
_BOUND_HERE = "__py2bin_bound_"

#: What ends the name of a function lowered with some of its parameters in
#: place, before which ones. See `Lowerer.built_in_place`.
_IN_PLACE = "__py2bin_in_place_"

#: What the headers call a parameter pack that is only handed on, as
#: `emplace_back(__A... __args)` does to an element's constructor. C++ takes
#: those by reference and forwards them. So one is never an object of the
#: function's own: it is what the caller handed over, and copied, moved or
#: built from according to what that was.
_HANDED_ON = _HANDED_BY_VALUE + "__args"

#: One by reference that is only handed on: a pack of py2bin's own, or one
#: the program has in nothing but `std::forward`.
_FORWARDED = ("__args_", "__forwarded_")

#: And one that is only read, which C++ takes as a `const T &`: written by
#: value there, so that a number stays one, and never an object of the
#: function's own either.
_HANDED_TO_READ = _HANDED_BY_VALUE + "__kept"

#: A function named so is the form of it whose every parameter taken by value
#: is what it is handed. It is what a table of virtual functions holds, whose
#: caller cannot know which function it calls: what is passed through one is
#: always an object the caller made for it.
_ALL_IN_PLACE = "__py2bin_in_place_all"

#: Where `throw held;` puts a local the throw leaves the scope of.
_RAISED_OUT = "__py2bin_raised_out"

#: And what begins the name of a pointer to such an object.
_OWNED = "__owned_"

#: What `#pragma py2bin taking NAME PLACE OTHER` reaches the parser as: where
#: argument PLACE of a call to NAME can be taken from, the call is to OTHER.
_TAKING_MARKER = "__py2bin_pragma_taking"

#: What `std::move(x)` is by here: a function answering its argument, named
#: for the class it was written out for. See the translator's `_strip_moves`.
_TAKEN = "__py2bin_taken"


@dataclasses.dataclass(frozen=True, slots=True)
class Member:
    name: str
    ctype: "CType"
    offset: int
    #: For a bitfield: how wide it is, and where in the storage unit at
    #: `offset` its low bit sits. `width` is None for an ordinary member,
    #: which is the whole of what tells the two apart.
    width: "int | None" = None
    bit: int = 0


def _way_to_a_base(held: "StructType", wanted: str) -> "tuple[int, ...] | None":
    """How the part of a C++ object that is its base `wanted` is reached.

    Read off the members the translator holds bases in: `__base`, `__base1`
    and on inside the object, and `__vbase_X`, a pointer to a shared one. So
    an offset, and one more for each such pointer followed. The nearest,
    where there are several, as the translator's own paths are.
    """

    pending: "list[tuple[StructType, tuple[int, ...]]]" = [(held, (0,))]
    while pending:
        seen, way = pending.pop(0)
        for one in seen.members or ():
            inner = one.ctype
            onward = (*way[:-1], way[-1] + one.offset)
            if one.name.startswith("__vbase_") and isinstance(inner, PointerType):
                inner, onward = inner.target, (*onward, 0)
            elif re.fullmatch(r"__base\d*", one.name) is None:
                continue
            if not isinstance(inner, StructType):
                continue
            if inner.name == wanted:
                return onward
            pending.append((inner, onward))
    return None


@dataclasses.dataclass(slots=True)
class StructType:
    """A struct or union, laid out by C's alignment and padding rules.

    Each member starts at the next offset satisfying its own alignment, and the
    whole object is padded to a multiple of the strictest member alignment so
    that arrays of it stay aligned. A union puts every member at offset 0 and
    takes the size of its largest. ``members`` is None until the body is seen,
    which is what makes a forward-declared ``struct T;`` an incomplete type
    that only a pointer may refer to.
    """

    name: str | None
    is_union: bool = False
    members: tuple[Member, ...] | None = None
    size: int = 0
    alignment: int = 1
    #: How far its members reach, before the padding at its end.
    reach: int = 0
    #: Whether a class derived from it may stand in that padding.
    spares: bool = False

    @property
    def kept(self) -> int:
        """How many bytes are this object's own wherever it stands.

        All of them, but where it is the base of another object whose members
        start in its padding, or where it is empty and has no room at all: a
        copy taking more would write over those members.
        """

        if is_empty_class(self):
            return 0
        return self.reach if self.spares else self.size

    def member(self, name: str) -> Member | None:
        for item in self.members or ():
            if item.name == name:
                return item
        # An anonymous member's members are this one's members. C11 says so
        # and the Windows SDK is written that way throughout: `STGMEDIUM`
        # holds an unnamed union of handles, and `m.hGlobal` reaches into it
        # without naming it. The offset is the anonymous member's plus the
        # inner one's, which is all that being inside it means.
        for item in self.members or ():
            if not item.name.startswith(_ANONYMOUS_MEMBER):
                continue
            if not isinstance(item.ctype, StructType):
                continue
            inner = item.ctype.member(name)
            if inner is not None:
                return dataclasses.replace(
                    inner, offset=item.offset + inner.offset
                )
        return None

    def __str__(self) -> str:
        keyword = "union" if self.is_union else "struct"
        return f"{keyword} {self.name}" if self.name else keyword


@dataclasses.dataclass(frozen=True, slots=True)
class _Hole:
    """A placeholder for the type an enclosing declarator has not built yet.

    ``int (*p)(void)`` is parsed inside-out: ``*p`` is read first, against a
    hole, and the ``(void)`` that follows the closing parenthesis is then
    substituted into it by :func:`_fill`. ``key`` keeps nested holes distinct.
    """

    key: int

    def __str__(self) -> str:  # pragma: no cover - only reachable on a bug
        return "?"


def _fill(ctype: "CType", hole: _Hole, actual: "CType") -> "CType":
    """Replace ``hole`` inside ``ctype`` with ``actual``."""

    if ctype == hole:
        return actual
    if isinstance(ctype, PointerType):
        return PointerType(_fill(ctype.target, hole, actual))
    if isinstance(ctype, ArrayType):
        return ArrayType(_fill(ctype.element, hole, actual), ctype.count)
    if isinstance(ctype, FunctionType):
        return FunctionType(
            _fill(ctype.result, hole, actual), ctype.parameters, ctype.convention
        )
    return ctype


def align_of(ctype: "CType") -> int:
    """The alignment ``ctype`` requires, in bytes."""

    if isinstance(ctype, (IntegerType, FloatingType)):
        return ctype.size
    if isinstance(ctype, PointerType):
        return 8
    if isinstance(ctype, ArrayType):
        return align_of(ctype.element)
    if isinstance(ctype, StructType):
        return ctype.alignment
    return 1


def is_empty_class(ctype: object) -> bool:
    """Whether a struct is a C++ class with nothing in it.

    The translator gives one a byte called `__empty`, since C has no struct
    without members; one that only derives from such classes is empty too.
    """

    return isinstance(ctype, StructType) and bool(ctype.members) and not ctype.is_union and all(
        one.name == "__empty"
        or re.fullmatch(r"__base\d*", one.name) is not None and is_empty_class(one.ctype)
        for one in ctype.members
    )


def _empties_inside(ctype: object, at: int = 0) -> "set[tuple[str, int]]":
    """Each empty class an object holds, and where: no two alike share a place."""

    if isinstance(ctype, ArrayType):
        element = ctype.element
        inside = _empties_inside(element)
        if not inside:
            return set()
        return {
            (name, at + place + index * (size_of(element) or 1))
            for index in range(ctype.count or 0) for name, place in inside
        }
    if not isinstance(ctype, StructType) or not ctype.members:
        return set()
    found = {(ctype.name, at)} if is_empty_class(ctype) else set()
    for one in ctype.members:
        found |= _empties_inside(one.ctype, at + one.offset)
    return found


def lay_out(
    struct: StructType,
    members: "list[tuple[str, CType] | tuple[str, CType, int]]",
    pack: "int | None" = None,
    alignments: "dict[str, int] | None" = None,
    at_least: int = 1,
) -> "list[tuple[str, int, int]]":
    """Assign member offsets and set the struct's size and alignment.

    A member given a width is a bitfield: it takes the next free bits, and
    starts a fresh unit only when it would otherwise cross a boundary of its
    own declared type. Under a `#pragma pack` there is no such boundary and
    the fields go in tight. Returns the bitfields whose bits ended up spread
    over more bytes than their own type is wide, which only a pack can do and
    which the caller must refuse: `load_bitfield` reads a field with a single
    load of its declared width, and there is no such load for those.

    `pack` is what `#pragma pack` last said: a cap on how far any member may
    be padded forward, and on the whole struct's own alignment. It is a cap
    and not a setting, which is what the directive means - a member whose
    type is already narrower than it keeps its own alignment.
    """

    placed: list[Member] = []
    offset = 0
    alignment = 1
    #: The next free bit, counted from the start of the struct, while a run of
    #: bitfields is being placed. -1 between runs.
    bit_at = -1
    #: Bitfields no single load can read; see the returned value.
    too_wide: "list[tuple[str, int, int]]" = []
    #: The empty classes placed so far, and how far the empty bases reach.
    empties: "set[tuple[str, int]]" = set()
    reaches = 0
    for entry in members:
        name, ctype = entry[0], entry[1]
        width = entry[2] if len(entry) > 2 else None
        member_alignment = align_of(ctype)
        if pack is not None:
            member_alignment = min(member_alignment, pack)
        # `__declspec(align(N))` / `__attribute__((aligned(N)))` on the
        # member: it can only widen. Both compilers let it win over a pack.
        member_alignment = max(member_alignment, (alignments or {}).get(name, 0))
        member_size = size_of(ctype) or 0
        alignment = max(alignment, member_alignment)
        if width is not None and not struct.is_union:
            if bit_at < 0:
                bit_at = offset * 8
            if width == 0:
                # Closes whatever run is being filled and takes no bits of its
                # own, which is the only thing C gives a zero width to mean. It
                # aligns to the declared type's own boundary, and a pack does
                # not narrow this one the way it narrows everything else.
                full = member_size * 8
                if full:
                    bit_at = (bit_at + full - 1) & ~(full - 1)
                offset = max(offset, (bit_at + 7) // 8)
                continue
            # A field takes the next free bits, and only starts further along
            # when it would otherwise cross a boundary of its own declared
            # type. Read as "a new unit whenever the declared size differs",
            # `unsigned char a : 3; unsigned int b : 5;` was given two separate
            # words and came out twice the size C gives it - and every struct
            # whose layout has to match something on disk or on a wire was
            # quietly wrong, because each field still read back what was
            # written to it.
            boundary = 0 if pack is not None else member_size * 8
            start = bit_at
            if boundary and start // boundary != (start + width - 1) // boundary:
                start = (start + boundary - 1) & ~(boundary - 1)
            # The unit a load reads: the narrowest aligned run of bytes that
            # holds the whole field. Narrowest because a wider one can reach
            # past the end of a packed struct.
            first, last = start // 8, (start + width - 1) // 8
            held = 1
            while last >= first - first % held + held:
                held *= 2
            if held > member_size:
                too_wide.append((name, held, member_size))
            unit_at = first - first % held
            placed.append(Member(name, ctype, unit_at, width, start - unit_at * 8))
            bit_at = start + width
            offset = max(offset, (bit_at + 7) // 8)
            continue
        bit_at = -1
        if struct.is_union:
            placed.append(Member(name, ctype, 0, width, 0))
            offset = max(offset, member_size)
            continue
        inside = _empties_inside(ctype)
        if re.fullmatch(r"__base\d*", name) is not None and is_empty_class(ctype):
            # C++ gives an empty base no room of its own: it stands where the
            # object begins, unless one of the same class stands there already.
            place = 0
            while any((one, place + where) in empties for one, where in inside):
                place = max(offset, place + member_alignment)
            placed.append(Member(name, ctype, place))
            reaches = max(reaches, place + member_size)
            empties |= {(one, place + where) for one, where in inside}
            continue
        # Pad forward to this member's own alignment.
        offset = (offset + member_alignment - 1) & ~(member_alignment - 1)
        while empties and any((one, offset + where) in empties for one, where in inside):
            offset += member_alignment
        empties |= {(one, offset + where) for one, where in inside}
        placed.append(Member(name, ctype, offset))
        if re.fullmatch(r"__base\d*", name) is not None and isinstance(ctype, StructType):
            reaches = max(reaches, offset + member_size)
            member_size = ctype.kept
        offset += member_size
    # Tail padding keeps an array of this type aligned.
    struct.members = tuple(placed)
    # `struct __declspec(align(16)) T` / `struct __attribute__((aligned(16)))
    # T`: the whole object is at least that aligned, and padded to it.
    alignment = max(alignment, at_least)
    struct.alignment = alignment
    struct.reach = offset
    offset = max(offset, reaches)
    struct.size = (offset + alignment - 1) & ~(alignment - 1)
    return too_wide


@dataclasses.dataclass(frozen=True, slots=True)
class OpaqueType:
    """A named type py2bin knows only as something a pointer can point at.

    ``PyObject`` is the motivating case: generated C never dereferences a Python
    object, it only passes the handle back to the interpreter. Modelling these
    as incomplete types is what lets the compiler reject ``*handle`` and
    ``handle + 1`` instead of inventing a layout it cannot know.
    """

    name: str

    def __str__(self) -> str:
        return self.name


CType = (
    VoidType
    | IntegerType
    | FloatingType
    | PointerType
    | ArrayType
    | FunctionType
    | OpaqueType
    | StructType
)

VOID = VoidType()

#: What each shape in the vetted table is as a C type, for a call written
#: with nothing declaring it: the table says the shape and this says how to
#: spell it. Only the kinds a result may have.
_CTYPE_OF_ABI: "dict[str, CType]" = {}

#: The file system calls a C program may make, and how many arguments each
#: takes. Named with the prefix because they are py2bin's own primitives, not
#: POSIX's own spelling: `open` is a name a program may use for its own.
_FILE_BUILTINS: dict[str, tuple[str, int]] = {
    "__py2bin_open": ("open", 3),
    "__py2bin_read": ("read", 3),
    "__py2bin_write": ("write", 3),
    "__py2bin_close": ("close", 1),
    "__py2bin_lseek": ("lseek", 3),
    "__py2bin_mkdir": ("mkdir", 2),
    "__py2bin_rmdir": ("rmdir", 1),
    "__py2bin_unlink": ("unlink", 1),
    "__py2bin_rename": ("rename", 2),
    "__py2bin_access": ("access", 2),
}

#: The names that stop the program rather than returning from it.
_EXIT_BUILTINS = frozenset({"exit", "_Exit", "abort"})

#: What `abort()` leaves behind. A shell reports 134 for SIGABRT, which is
#: what a caller looking for an abort will be testing for.
_ABORT_STATUS = 134

#: Bytes the heap reserves the first time a program asks for memory. One
#: anonymous mapping, made on demand, never grown and never given back -- see
#: :class:`py2bin.native.ir.HeapInit`. <stdlib.h> quotes this same number as
#: __PY2BIN_ARENA_BYTES, so the allocator's idea of where the arena ends and
#: the reservation itself cannot drift apart.
ARENA_BYTES = 64 * 1024 * 1024
CHAR = IntegerType("char", 1, True, 1)
SCHAR = IntegerType("signed char", 1, True, 1)
UCHAR = IntegerType("unsigned char", 1, False, 1)
#: C says char16_t and char32_t are exactly these widths, and unsigned.
CHAR16 = IntegerType("char16_t", 2, False, 2)
CHAR32 = IntegerType("char32_t", 4, False, 3)
#: `wchar_t` is whatever the platform says it is: two bytes on Windows,
#: four everywhere else. A wide literal is encoded to match, so a program
#: that builds for both gets the platform's own answer on each.
WCHAR_NARROW = IntegerType("wchar_t", 2, False, 2)
WCHAR_WIDE = IntegerType("wchar_t", 4, True, 3)


def wchar_for(target: str) -> IntegerType:
    return WCHAR_NARROW if target.startswith("windows-") else WCHAR_WIDE


#: The three C spells as typedefs a platform supplies and py2bin has as
#: keywords. A header may write its own definition of any of them - a C
#: runtime's does - and what that definition has to agree with is here.
#: `wchar_t` maps to nothing because its width is the target's answer, which
#: only :func:`wchar_for` knows.
_PLATFORM_TYPE_NAMES = {
    "wchar_t": None,
    "char16_t": CHAR16,
    "char32_t": CHAR32,
}


#: What each prefix means, except `L`, whose answer the target decides.
_WIDE_CHAR_TYPES = {"u": CHAR16, "U": CHAR32}
SHORT = IntegerType("short", 2, True, 2)
USHORT = IntegerType("unsigned short", 2, False, 2)
INT = IntegerType("int", 4, True, 3)
UINT = IntegerType("unsigned int", 4, False, 3)
LONG = IntegerType("long", 8, True, 4)
ULONG = IntegerType("unsigned long", 8, False, 4)
LLONG = IntegerType("long long", 8, True, 5)
ULLONG = IntegerType("unsigned long long", 8, False, 5)
BOOL = IntegerType("_Bool", 1, False, 0)
# Floating ranks sit above every integer rank, which is what makes the usual
# arithmetic conversions pick the floating type in a mixed expression.
FLOAT = FloatingType("float", 4, 6)
DOUBLE = FloatingType("double", 8, 7)
#: `long double` is a type of its own, as C requires, and has the format of
#: `double`, as C allows (C11 6.2.5p10: its values include those of double,
#: and may be no more than those). <float.h> says so: every LDBL_ macro there
#: is the DBL_ one. A platform whose own compiler makes it wider prints more
#: digits of a long double than this does, and the same digits of a double.
LONG_DOUBLE = FloatingType("long double", 8, 8)

_CTYPE_OF_ABI.update(
    {
        "int": INT,
        "bool": INT,
        "float": DOUBLE,
        "void": VOID,
        "ptr": PointerType(VOID),
        # What a `SOCKET` is: a word wide enough to hold a pointer, which
        # the callee treats as a number and never follows.
        "handle": ULLONG,
    }
)

#: `long` on Windows, which is four bytes there and eight everywhere else.
#: Windows is LLP64: it widened its pointers and left `long` where it was, so
#: `LONG` in a platform header is a 32-bit field. py2bin was LP64 on every
#: target, on the reasoning that it never shared a layout with a platform C
#: library - which was true while it compiled nobody's headers but its own,
#: and stopped being true the day it compiled a vendor's. `FORMATETC` holds a
#: `LONG`, and eight bytes where the platform has four moves every member
#: after it and makes the struct the wrong size to hand to anything.
#:
#: The rank stays where `long`'s rank is. Rank is the order the usual
#: arithmetic conversions go in, not a width, and `long` outranks `int` on
#: Windows as everywhere else even though the two are the same size there.
LONG_LLP64 = IntegerType("long", 4, True, 4)
ULONG_LLP64 = IntegerType("unsigned long", 4, False, 4)


def long_for(target: str) -> IntegerType:
    return LONG_LLP64 if target.startswith("windows-") else LONG


def ulong_for(target: str) -> IntegerType:
    return ULONG_LLP64 if target.startswith("windows-") else ULONG


def typedefs_for(target: str) -> "dict[str, CType]":
    """The standard typedefs, with the ones a data model decides settled.

    `size_t` and the pointer-width integers are as wide as a pointer on every
    target; on Windows that is not `unsigned long`, which is why they are
    named here rather than left to whatever `long` turned out to be.
    """

    found = dict(_TYPEDEFS)
    if target.startswith("windows-"):
        found.update(
            {
                "ssize_t": LLONG,
                "size_t": ULLONG,
                "ptrdiff_t": LLONG,
                "intptr_t": LLONG,
                "uintptr_t": ULLONG,
            }
        )
    return found


# The model everywhere but Windows: LP64, where a `long` and a pointer are
# both eight bytes.
_TYPEDEFS: dict[str, CType] = {
    "Py_ssize_t": LLONG,
    "ssize_t": LONG,
    "size_t": ULONG,
    "ptrdiff_t": LONG,
    "intptr_t": LONG,
    "uintptr_t": ULONG,
    "intmax_t": LLONG,
    "uintmax_t": ULLONG,
    "int8_t": SCHAR,
    "uint8_t": UCHAR,
    "int16_t": SHORT,
    "uint16_t": USHORT,
    "int32_t": INT,
    "uint32_t": UINT,
    "int64_t": LLONG,
    "uint64_t": ULLONG,
}

# Types that exist only behind a pointer. Every one of them is a real CPython or
# C library object whose layout py2bin deliberately does not model.
_OPAQUE_NAMES = frozenset(
    {"PyObject", "PyTypeObject", "PyThreadState", "PyCodeObject", "FILE"}
)

_UNSIGNED_COUNTERPART = {
    INT: UINT,
    LONG: ULONG,
    LLONG: ULLONG,
    # And the Windows `long`, which is its own type at its own width.
    LONG_LLP64: ULONG_LLP64,
}

_TYPE_KEYWORDS = frozenset(
    {
        "void",
        "char",
        "short",
        "int",
        "long",
        "signed",
        "unsigned",
        "_Bool",
        "float",
        "double",
        "wchar_t",
        "char16_t",
        "char32_t",
    }
)
# Qualifiers py2bin can honour by ignoring them. ``const`` and ``restrict``
# constrain the program, not the generated code, and every C local here lives
# in addressable stack memory that is loaded and stored on each access, which
# is what ``volatile`` asks for. ``_Atomic`` is deliberately absent: accepting
# it would promise an atomicity this backend does not emit.
#: `__restrict` and `__restrict__` are how a header spells C99's `restrict`
#: for a compiler that predates it, and headers still write them. A qualifier
#: rather than a specifier, because that is where they are written: after the
#: `*` of a pointer, which is where a specifier is never looked for.
_QUALIFIERS = frozenset(
    {"const", "volatile", "restrict", "__restrict", "__restrict__"}
)

_SPECIFIER_COMBINATIONS: dict[tuple[str, ...], CType] = {
    ("void",): VOID,
    ("_Bool",): BOOL,
    ("char16_t",): CHAR16,
    ("char32_t",): CHAR32,
    ("char",): CHAR,
    ("signed", "char"): SCHAR,
    ("char", "signed"): SCHAR,
    ("unsigned", "char"): UCHAR,
    ("char", "unsigned"): UCHAR,
    ("short",): SHORT,
    ("short", "int"): SHORT,
    ("signed", "short"): SHORT,
    ("signed", "short", "int"): SHORT,
    ("unsigned", "short"): USHORT,
    ("unsigned", "short", "int"): USHORT,
    ("int",): INT,
    ("signed",): INT,
    ("signed", "int"): INT,
    ("unsigned",): UINT,
    ("unsigned", "int"): UINT,
    ("long",): LONG,
    ("long", "int"): LONG,
    ("signed", "long"): LONG,
    ("signed", "long", "int"): LONG,
    ("unsigned", "long"): ULONG,
    ("unsigned", "long", "int"): ULONG,
    ("long", "long"): LLONG,
    ("long", "long", "int"): LLONG,
    ("signed", "long", "long"): LLONG,
    ("signed", "long", "long", "int"): LLONG,
    ("unsigned", "long", "long"): ULLONG,
    ("unsigned", "long", "long", "int"): ULLONG,
    ("float",): FLOAT,
    ("double",): DOUBLE,
    ("long", "double"): LONG_DOUBLE,
}

#: Specifier lists that name a real C type py2bin will not pretend to have.
#: There are none at present; the table stays so that one can be named.
_REJECTED_COMBINATIONS: dict[tuple[str, ...], str] = {}


def size_of(ctype: CType) -> int | None:
    """The size in bytes of ``ctype``, or None when it is incomplete."""

    if isinstance(ctype, (IntegerType, FloatingType)):
        return ctype.size
    if isinstance(ctype, PointerType):
        return 8
    if isinstance(ctype, ArrayType):
        element = size_of(ctype.element)
        if element is None or ctype.count is None:
            return None
        return element * ctype.count
    if isinstance(ctype, StructType):
        return ctype.size if ctype.members is not None else None
    return None


def is_signed(ctype: CType) -> bool:
    return isinstance(ctype, IntegerType) and ctype.signed


def is_integer(ctype: CType) -> bool:
    return isinstance(ctype, IntegerType)


def is_floating(ctype: CType) -> bool:
    return isinstance(ctype, FloatingType)


def is_arithmetic(ctype: CType) -> bool:
    """C's arithmetic types: the integer types and the floating ones."""

    return isinstance(ctype, (IntegerType, FloatingType))


def is_scalar(ctype: CType) -> bool:
    return isinstance(ctype, (IntegerType, FloatingType, PointerType))


class _KeptAs(int):
    """An enumerator of `enum Size : long long`, which is of that type."""

    def __new__(cls, value: int, kept: CType) -> "_KeptAs":
        made = super().__new__(cls, value)
        made.kept = kept
        return made


def promote(ctype: CType) -> CType:
    """C's integer promotions: everything narrower than int becomes int."""

    if isinstance(ctype, IntegerType) and ctype.rank < INT.rank:
        return INT
    return ctype


def arithmetic_conversions(left: CType, right: CType) -> CType:
    """C11 6.3.1.8 with the floating types in front, as the standard orders it.

    If either operand is floating, the common type is the wider of the two
    floating types (or the one floating type when the other operand is an
    integer); only when both are integers do the integer rules apply.
    """

    if is_floating(left) or is_floating(right):
        if left == LONG_DOUBLE or right == LONG_DOUBLE:
            return LONG_DOUBLE
        if left == DOUBLE or right == DOUBLE:
            return DOUBLE
        return FLOAT
    return usual_conversions(left, right)


def usual_conversions(left: IntegerType, right: IntegerType) -> IntegerType:
    """C11 6.3.1.8 for two integer operands."""

    left = promote(left)
    right = promote(right)
    if left == right:
        return left
    if left.signed == right.signed:
        return left if left.rank > right.rank else right
    unsigned, signed = (left, right) if not left.signed else (right, left)
    if unsigned.rank >= signed.rank:
        return unsigned
    if signed.size > unsigned.size:
        return signed
    return _UNSIGNED_COUNTERPART[signed]


def _same_shape(left: CType, right: CType) -> bool:
    """Two complete structs (or unions) that differ in their tag alone.

    Every member has the same name, type, offset and bitfield placement, and
    the whole has the same size and alignment - so a program reading either
    reads the same bytes under the same names.
    """

    if not (isinstance(left, StructType) and isinstance(right, StructType)):
        return False
    if left.is_union != right.is_union or left.members is None or right.members is None:
        return False
    if (
        left.size != right.size
        or left.alignment != right.alignment
        or len(left.members) != len(right.members)
    ):
        return False
    return all(
        mine.name == theirs.name
        and mine.offset == theirs.offset
        and mine.width == theirs.width
        and mine.bit == theirs.bit
        and (mine.ctype == theirs.ctype or _same_shape(mine.ctype, theirs.ctype))
        for mine, theirs in zip(left.members, right.members)
    )


def _holds_floating(ctype: "CType") -> bool:
    """Whether a floating member is anywhere inside this."""

    if isinstance(ctype, FloatingType):
        return True
    if isinstance(ctype, ArrayType):
        return _holds_floating(ctype.element)
    if isinstance(ctype, StructType) and ctype.members is not None:
        return any(_holds_floating(member.ctype) for member in ctype.members)
    return False


def _a_floating_union(ctype: "CType") -> bool:
    """Whether a union with a floating member is anywhere inside this."""

    if isinstance(ctype, ArrayType):
        return _a_floating_union(ctype.element)
    if not isinstance(ctype, StructType) or ctype.members is None:
        return False
    if ctype.is_union:
        return _holds_floating(ctype)
    return any(_a_floating_union(member.ctype) for member in ctype.members)


def _homogeneous_floating(ctype: "StructType") -> bool:
    """Whether AAPCS64 hands this over in its floating-point registers.

    One to four members, every one of them the same floating type however
    they are nested: `struct { float x, y; }` is, and `struct { float x; int
    n; }` is not. A union with any floating member counts, which is wider than
    the rule - it refuses a union nobody hands a DLL by value, rather than
    guessing which of its members decides.
    """

    if _a_floating_union(ctype):
        return True
    leaves: "list[CType]" = []

    def walk(held: "CType") -> bool:
        # False as soon as this cannot be one, so an array of a thousand stops
        # at its fifth element.
        if isinstance(held, ArrayType):
            if held.count is None:
                return False
            return all(walk(held.element) for _ in range(held.count))
        if isinstance(held, StructType):
            if held.members is None:
                return False
            return all(walk(member.ctype) for member in held.members)
        leaves.append(held)
        return len(leaves) <= 4 and isinstance(held, FloatingType)

    if not walk(ctype) or not leaves:
        return False
    return len({leaf.size for leaf in leaves}) == 1


def compatible(left: CType, right: CType) -> bool:
    """Assignment compatibility for pointers, ignoring qualifiers."""

    if left == right:
        return True
    if isinstance(left, PointerType) and isinstance(right, PointerType):
        # C11 6.3.2.3 converts between void * and a pointer to an OBJECT only.
        # A pointer to a function is not one, and the standard gives no
        # conversion at all in either direction, so it needs an explicit cast.
        if isinstance(left.target, FunctionType) or isinstance(
            right.target, FunctionType
        ):
            return False
        if isinstance(left.target, VoidType) or isinstance(right.target, VoidType):
            return True
        return left.target == right.target or _arrays_agree(
            left.target, right.target
        )
    return False


# --- the C syntax tree -------------------------------------------------------


@dataclasses.dataclass(slots=True)
class Node:
    token: Token


@dataclasses.dataclass(slots=True)
class IntLiteral(Node):
    value: int
    ctype: CType


@dataclasses.dataclass(slots=True)
class Designated:
    """`.name = value` or `[3] = value` in a braced initializer.

    The path is what is written before the `=`: a member's name or an
    element's index, and more of them where the designator goes on into what
    it names - `.box.corner[1] = 4`.
    """

    token: Token
    path: "list[str | int]"
    value: object


@dataclasses.dataclass(slots=True)
class FloatLiteral(Node):
    value: float
    ctype: CType


@dataclasses.dataclass(slots=True)
class StringLiteral(Node):
    #: Bytes for a plain or `u8` literal; code points for a wide one, which
    #: cannot become code units until the target says how wide one is.
    data: "bytes | tuple[int, ...]"
    kind: str = ""

    def bytes_for(self, target: str) -> bytes:
        """The literal's bytes, terminator included, for this target."""

        if isinstance(self.data, bytes):
            return self.data + b"\0"
        width = _unit_width(self.kind, target)
        out = bytearray()
        for point in self.data:
            out.extend(_code_units(point, width))
        out.extend(bytes(width))
        return bytes(out)

    def element_for(self, target: str) -> "CType":
        """The type of one element of the array this literal is."""

        if isinstance(self.data, bytes):
            return CHAR
        if self.kind == "u":
            return CHAR16
        if self.kind == "U":
            return CHAR32
        return wchar_for(target)


def _unit_width(kind: str, target: str) -> int:
    if kind == "u":
        return 2
    if kind == "U":
        return 4
    return wchar_for(target).size


def _code_units(point: int, width: int) -> bytes:
    """One code point as code units of `width` bytes, little-endian.

    Two bytes means UTF-16, and a character outside the basic plane becomes
    a surrogate pair - which is what makes `L"..."` on Windows different
    from `L"..."` anywhere else, rather than merely narrower.
    """

    if width == 2 and point > 0xFFFF:
        point -= 0x10000
        high = 0xD800 + (point >> 10)
        low = 0xDC00 + (point & 0x3FF)
        return high.to_bytes(2, "little") + low.to_bytes(2, "little")
    return point.to_bytes(width, "little")


@dataclasses.dataclass(slots=True)
class Identifier(Node):
    name: str


@dataclasses.dataclass(slots=True)
class Unary(Node):
    operator: str
    operand: Node


@dataclasses.dataclass(slots=True)
class IncDec(Node):
    operator: str  # "++" or "--"
    operand: Node
    prefix: bool


@dataclasses.dataclass(slots=True)
class Binary(Node):
    operator: str
    left: Node
    right: Node


@dataclasses.dataclass(slots=True)
class Logical(Node):
    operator: str  # "&&" or "||"
    left: Node
    right: Node


@dataclasses.dataclass(slots=True)
class Conditional(Node):
    test: Node
    body: Node
    alternative: Node


@dataclasses.dataclass(slots=True)
class Assignment(Node):
    operator: str  # "=", "+=", ...
    target: Node
    value: Node


@dataclasses.dataclass(slots=True)
class Comma(Node):
    left: Node
    right: Node


@dataclasses.dataclass(slots=True)
class Call(Node):
    name: str
    arguments: list[Node]


@dataclasses.dataclass(slots=True)
class CallThrough(Node):
    """``EXPR(args)`` where ``EXPR`` is not a bare name.

    ``(*p)(1)``, ``ops[i](1)`` and ``s.op(1)`` all land here. A call written as
    a bare name is a :class:`Call`, whose name may still turn out to name an
    object of function-pointer type rather than a function.
    """

    target: Node
    arguments: list[Node]


@dataclasses.dataclass(slots=True)
class MemberAccess(Node):
    base: Node
    name: str
    through_pointer: bool


@dataclasses.dataclass(slots=True)
class Index(Node):
    base: Node
    offset: Node


@dataclasses.dataclass(slots=True)
class Cast(Node):
    ctype: CType
    operand: Node


@dataclasses.dataclass(slots=True)
class TypeArgument(Node):
    """A type written where an argument goes, which only `va_arg` does."""

    ctype: "CType"


@dataclasses.dataclass(slots=True)
class SizeofType(Node):
    ctype: CType


@dataclasses.dataclass(slots=True)
class BytesOf(Node):
    """`__py2bin_bytes_of(T)`: the bytes that are such an object's own.

    `sizeof` it, but for a class that may be the base of another whose
    members stand in its padding. See `StructType.kept`.
    """

    ctype: "CType | None"
    operand: "Node | None"


@dataclasses.dataclass(slots=True)
class AlignofType(Node):
    """`alignof(T)` - what the layout rules already work out for every type.

    A separate node from `sizeof` because the two differ wherever padding
    does: `struct { char c; double d; }` is sixteen bytes and aligns to
    eight.
    """

    ctype: CType


@dataclasses.dataclass(slots=True)
class SizeofExpression(Node):
    operand: Node


@dataclasses.dataclass(slots=True)
class CompoundLiteral(Node):
    """`(TYPE){ ... }` - an object with no name, made where it is written.

    It is an lvalue: `&(int){ 5 }` is a pointer to it and `(int[]){ 1, 2 }`
    decays like any array. It lives as long as the block around it, and is
    filled again each time the expression is reached.
    """

    ctype: "CType"
    initializer: object


# --- statements --------------------------------------------------------------


@dataclasses.dataclass(slots=True)
class Declaration(Node):
    entries: list[tuple[CType, str, object]]  # (type, name, initializer)
    #: `static int n = 0;` inside a block. One object for the whole program,
    #: named only where it was written.
    stored: bool = False
    #: Said to be `const`, so an object it declares is not one to take from.
    fixed: bool = False
    #: The strictest alignment asked for of the objects it declares, or 0.
    aligned: int = 0


@dataclasses.dataclass(slots=True)
class ExpressionStatement(Node):
    expression: Node | None


@dataclasses.dataclass(slots=True)
class Compound(Node):
    body: list[Node]


@dataclasses.dataclass(slots=True)
class If(Node):
    test: Node
    body: Node
    alternative: Node | None


@dataclasses.dataclass(slots=True)
class While(Node):
    test: Node
    body: Node


@dataclasses.dataclass(slots=True)
class DoWhile(Node):
    body: Node
    test: Node


@dataclasses.dataclass(slots=True)
class For(Node):
    initializer: Node | None
    test: Node | None
    step: Node | None
    body: Node


@dataclasses.dataclass(slots=True)
class Switch(Node):
    control: Node
    body: Node


@dataclasses.dataclass(slots=True)
class Labeled(Node):
    kind: str  # "case" | "default" | "label"
    value: object  # constant expression node, or the label name
    statement: Node | None


@dataclasses.dataclass(slots=True)
class Goto(Node):
    name: str


@dataclasses.dataclass(slots=True)
class Break(Node):
    pass


@dataclasses.dataclass(slots=True)
class Continue(Node):
    pass


@dataclasses.dataclass(slots=True)
class Return(Node):
    value: Node | None


@dataclasses.dataclass(slots=True)
class Function:
    name: str
    result: CType
    parameters: list[tuple[CType, str]]
    #: ``None`` while only a prototype has been seen. py2bin has no linker, so a
    #: prototype that never acquires a body cannot be called -- but declaring
    #: one is still the ordinary way to write mutual recursion in C.
    body: Compound | None
    token: Token
    #: Whether the parameter list ended with `...`. The extra arguments are
    #: promoted and written into a run of 8-byte cells, whose address is what
    #: `va_start` hands back - so `va_arg` is a load and a step forward.
    variadic: bool = False
    #: The calling convention a declaration of it named: see
    #: :attr:`FunctionType.convention`. Any declaration naming one is enough,
    #: since a prototype and its definition are one function.
    convention: "str | None" = None


@dataclasses.dataclass(slots=True)
class GlobalObject:
    """A file-scope object: one with static storage duration.

    C initializes such an object before the program starts and gives it zero
    when no initializer is written, so ``initializer`` may only be a constant
    expression -- there is nothing running yet that could evaluate anything
    else.
    """

    name: str
    ctype: CType
    initializer: object
    token: Token
    aligned: int = 0


@dataclasses.dataclass(slots=True)
class TranslationUnit:
    functions: dict[str, Function]
    externs: dict[str, CType]  # local name -> declared C result type
    enumerators: dict[str, int] = dataclasses.field(default_factory=dict)
    globals: dict[str, GlobalObject] = dataclasses.field(default_factory=dict)
    #: A function this program declares, never defines, and that a library
    #: the program named is claimed to hold: the symbol, the kind of each
    #: argument, and the kind of the result. Read alongside the vetted table.
    library_symbols: dict[str, tuple[str, tuple[str, ...], str]] = (
        dataclasses.field(default_factory=dict)
    )
    #: A file-scope object the program declares `extern` and nothing here
    #: defines. Kept rather than refused where it is written, so that the
    #: refusal can happen where the name is read instead - which for most of
    #: these is nowhere at all.
    declared_elsewhere: dict[str, CType] = dataclasses.field(default_factory=dict)
    #: What each extern takes, in order, read off its prototype. `externs`
    #: keeps only the result, which is all a call's value needs - but whether
    #: an object handed to one is a reference C++ bound depends on what the
    #: parameter points at, and the vetted table says only "a pointer".
    extern_parameters: "dict[str, tuple[CType, ...]]" = dataclasses.field(
        default_factory=dict
    )
    #: Struct tag -> the functions that copy-construct and copy-assign one.
    #: See `_OWNING_MARKER`.
    owning: "dict[str, tuple[str, str]]" = dataclasses.field(
        default_factory=dict
    )
    #: Struct tag -> the constructor that builds one from nothing.
    builds: "dict[str, str]" = dataclasses.field(default_factory=dict)
    #: Struct tag -> what moves one: see `_MOVES_MARKER`.
    moves: "dict[str, tuple[str, str, bool, str]]" = dataclasses.field(
        default_factory=dict
    )
    #: Function -> which argument may be taken from, and the one that takes.
    taking: "dict[str, list[tuple[tuple[int, ...], int | None, str]]]" = dataclasses.field(default_factory=dict)
    #: Copying function -> the struct it copies, and whether it builds one.
    copiers: "dict[str, tuple[str, bool]]" = dataclasses.field(default_factory=dict)
    #: Functions named somewhere in the form `_ALL_IN_PLACE` ends the name of.
    wholly_placed: "tuple[str, ...]" = ()


# --- parser ------------------------------------------------------------------


_BINARY_PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "|": 3,
    "^": 4,
    "&": 5,
    "==": 6,
    "!=": 6,
    "<": 7,
    "<=": 7,
    ">": 7,
    ">=": 7,
    "<<": 8,
    ">>": 8,
    "+": 9,
    "-": 9,
    "*": 10,
    "/": 10,
    "%": 10,
}

_ASSIGNMENTS = {"=", "+=", "-=", "*=", "/=", "%=", "<<=", ">>=", "&=", "|=", "^="}

_RESERVED = frozenset(
    {
        "auto",
        "break",
        "case",
        "continue",
        "default",
        "do",
        "else",
        "extern",
        "for",
        "goto",
        "if",
        "register",
        "return",
        "sizeof",
        "static",
        "switch",
        "while",
        *_TYPE_KEYWORDS,
        *_QUALIFIERS,
    }
)

#: What may stand among the specifiers of a declaration and is no type.
_DECORATIONS = ("__declspec", "__attribute__", "__attribute", "_Alignas")

#: `typedef char __py2bin_align_NAME[N];` in front of `NAME`, in one struct
#: or one block: how the C++ stage says `alignas(N)`, a declaration being
#: what every pass of it knows how to carry. With no NAME it is the struct's.
_AN_ALIGNMENT = "__py2bin_align_"

_UNSUPPORTED_KEYWORDS = {
    "static": "'static' is accepted on a declaration - at file scope, where all "
    "it limits is a linkage py2bin's single translation unit has no way to "
    "escape, and inside a block, where it gives the object static storage. It "
    "is not accepted here, which is not a place C puts it either",
    "register": "the 'register' storage class is not accepted",
    "auto": "the 'auto' storage class is not accepted",
    "_Complex": "complex types are not implemented",
    "_Atomic": "atomic types are not implemented; py2bin emits no atomic instructions",
    "_Thread_local": "thread-local storage is not implemented",
}

#: Specifiers that say how a call should be made rather than what anything
#: is. py2bin decides that for itself, so each is read and dropped. Refusing
#: them instead bought nothing and cost everything: `static inline` is how a
#: platform header writes every small function, so a fetched SDK header set
#: stopped at its first one.
_IGNORED_SPECIFIERS = frozenset(
    {
        "inline", "__inline", "__inline__", "__forceinline",
        # C11's promise that a function does not come back. Nothing here is
        # built on the promise, so it is read and dropped like `inline`.
        "_Noreturn",
        # How a call is made, which py2bin decides for itself from the
        # target - so each of these says nothing here and is read and
        # dropped. A platform header writes one on nearly every prototype,
        # and refusing them stopped a header at its first line.
        "__cdecl", "_cdecl", "__stdcall", "_stdcall", "__fastcall",
        "_fastcall", "__thiscall", "__vectorcall", "__clrcall",
        # A promise the author makes to the compiler about aliasing. C99
        # spells it `restrict`, which is already read and dropped; these are
        # the spellings a header uses to say the same thing before C99.
        "__restrict", "__restrict__",
    }
)

#: The convention Windows declares its API and its interfaces in. Still read
#: and dropped as a specifier - it changes no call py2bin makes to a function
#: it compiled - but where it is written the declaration is kept marked: the
#: other side may be code Windows compiled, which takes a struct small enough
#: to fit a register as its bytes and a double in a register of its own, and
#: a call to it has to be made the way that code reads one.
_PLATFORM_CONVENTIONS = frozenset({"__stdcall", "_stdcall"})

#: What an `__attribute__` may say that changes where a member sits. Refused
#: by name rather than dropped, for the reason `__declspec(align)` is: a
#: struct laid out differently from the one written runs and is wrong, and
#: nothing says so. Everything else an attribute says - that a function is
#: unused, deprecated, noreturn, visible - changes no byte py2bin emits.
_LAYOUT_ATTRIBUTES = frozenset({"packed", "aligned", "__packed__", "__aligned__"})



def _stored_declarations(node: object) -> "list[Declaration]":
    """Every `static` declaration inside a body, at any depth.

    Walked over the dataclass fields rather than through a visitor per node
    type: what is wanted is one kind of node, and every other kind only has
    to be looked through.
    """

    found: "list[Declaration]" = []
    seen: "set[int]" = set()
    pending: "list[object]" = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, (list, tuple)):
            pending.extend(current)
            continue
        if not isinstance(current, Node) or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, Declaration) and current.stored:
            found.append(current)
        for field in dataclasses.fields(current):
            if field.name == "token":
                continue
            pending.append(getattr(current, field.name))
    return found

class Parser:
    def __init__(self, tokens: list[Token], filename: str, target: str = ""):
        self.tokens = tokens
        self.filename = filename
        #: Needed here only for `wchar_t`, whose width the platform decides.
        self.target = target
        self.index = 0
        self.functions: dict[str, Function] = {}
        #: Above zero while a function's own parameters are being read.
        self.parameters_being_read = 0
        #: Set while a member of a struct or a typedef is read: C lets
        #: neither have a length that varies.
        self.constant_bounds = 0
        #: Declared `f()`, saying nothing of parameters, and not yet said.
        self.unprototyped: set[str] = set()
        self.externs: dict[str, CType] = {}
        #: What each of those takes, in order. See TranslationUnit.
        self.extern_parameters: "dict[str, tuple[CType, ...]]" = {}
        #: Struct tag -> its copy constructor and its assignment.
        self.owning: "dict[str, tuple[str, str]]" = {}
        #: Struct tag -> the constructor that builds one from nothing.
        self.builds: "dict[str, str]" = {}
        self.spares: "set[str]" = set()
        #: Struct tag -> what moves one, and what takes where another copies.
        self.moves: "dict[str, tuple[str, str, bool, str]]" = {}
        self.taking: "dict[str, list[tuple[tuple[int, ...], int | None, str]]]" = {}
        #: Shared libraries the program named, and which symbols each claims.
        self.libraries: "list[tuple[str, frozenset[str]]]" = []
        #: Where each symbol taken from one of them comes from.
        self.symbol_libraries: dict[str, str] = {}
        #: The shape of a call to each, read off the prototype.
        self.library_symbols: "dict[str, tuple[str, tuple[str, ...], str]]" = {}
        #: Every name this unit calls, worked out once when first asked.
        self._names_called: "set[str] | None" = None
        #: What `#pragma pack` last said, and what `push` saved. None is the
        #: ABI's own answer, which is what a file without one gets.
        self.pack: "int | None" = None
        self.pack_stack: "list[int | None]" = []
        # struct/union tags are shared across the translation unit, so a
        # tag mentioned inside its own body refers to the same type.
        self.struct_tags: dict[str, StructType] = {}
        #: The strictest `__declspec(align(N))` / `__attribute__((aligned(N)))`
        #: read since a struct or one of its members last took it. A member
        #: starts at a multiple of the larger of its own alignment and this;
        #: a struct is padded to at least this.
        self.requested_alignment: int = 0
        #: And how much of that `_Alignas` asked, which is only ever of what
        #: is being declared.
        self.object_alignment: int = 0
        #: What a marker asked for the next object of that name.
        self.alignments_marked: "dict[str, int]" = {}
        # Copied per parse: a typedef in one translation unit must not
        # leak into the next compilation in the same process.
        self.typedefs: dict[str, CType] = typedefs_for(target)
        #: The names each open block has declared as *objects*, innermost
        #: last. C says a declaration takes the name away from whatever had
        #: it: `struct path path;` and from there on `path` is the variable,
        #: not the typedef - which is what lets a program keep a
        #: `std::filesystem::path` in something called `path`. Without this
        #: the statement after it read as a declaration whose type is `path`
        #: and stopped at the `=`.
        self.shadowing: list[set[str]] = [set()]
        self.enum_tags: dict[str, CType] = {}
        self.enumerators: dict[str, int] = {}
        #: The `const` whole numbers in scope whose value is known, a layer to
        #: a block like `shadowing` - and None for a name that is something
        #: else there. C++ takes one wherever it wants a constant, and
        #: compilers of C do as well.
        self.settled: "list[dict[str, int | None]]" = [{}]
        self.globals: dict[str, GlobalObject] = {}
        self.declared_elsewhere: dict[str, CType] = {}
        # Set by declarator() to the token its name came from, so a caller that
        # needs to point an error at the name does not have to guess.
        self.declared_token: Token = self.tokens[0]
        # Set by declarator() beside it: when the type it built is a function,
        # the function's own parameters WITH their names, which the type alone
        # does not keep (a FunctionType is compared structurally, and names
        # are not part of what makes two function types the same). `None`
        # when the declarator built no function of its own - an object, or a
        # function type inherited whole from a typedef.
        self.declared_parameters: tuple[tuple[CType, str], ...] | None = None
        self.holes = 0

    # --- token helpers ---

    @property
    def token(self) -> Token:
        return self.tokens[self.index]

    def peek(self, distance: int = 1) -> Token:
        return self.tokens[min(self.index + distance, len(self.tokens) - 1)]

    def error(self, message: str, token: Token | None = None):
        location = token or self.token
        raise CCompileError(
            location.origin or self.filename, location.line, location.column, message
        )

    def at(self, value: str) -> bool:
        return self.token.value == value and self.token.kind in {"symbol", "identifier"}

    def accept(self, value: str) -> bool:
        if not self.at(value):
            return False
        self.index += 1
        return True

    def take(self, value: str | None = None) -> Token:
        token = self.token
        if value is not None and not self.at(value):
            self.error(f"expected {value!r}, found {self.describe(token)}")
        self.index += 1
        return token

    @staticmethod
    def describe(token: Token) -> str:
        if token.kind == "eof":
            return "end of file"
        if token.kind == "string":
            return "a string literal"
        return repr(token.value)

    def identifier(self) -> Token:
        token = self.token
        if token.kind != "identifier":
            self.error(f"expected an identifier, found {self.describe(token)}")
        if token.value in _RESERVED or token.value in _UNSUPPORTED_KEYWORDS:
            self.error(f"{token.value!r} is a keyword and cannot be used as a name")
        self.index += 1
        return token

    # --- types ---

    def shadowed(self, name: str) -> bool:
        """Whether something declared here has taken that name from its type."""

        for scope in reversed(self.shadowing):
            if name in scope:
                return True
        return False

    def declares_an_object(self, name: str) -> None:
        """Note that this block has given that name to something."""

        if name:
            self.shadowing[-1].add(name)

    def at_type(self) -> bool:
        token = self.token
        if token.kind != "identifier":
            return False
        name = str(token.value)
        if name in _UNSUPPORTED_KEYWORDS:
            return True
        if name in _TYPE_KEYWORDS or name in _QUALIFIERS:
            return True
        if name in {"struct", "union", "enum", "typedef", "_Alignas"}:
            return True
        if name in self.typedefs:
            return not self.shadowed(name)
        if name in _OPAQUE_NAMES:
            if self.shadowed(name):
                return False
            # 'PyObject x' is not something py2bin can lay out, but 'PyObject *x'
            # is a handle. Only the pointer form is a type here.
            return self.peek().value == "*"
        return False

    def enum_specifier(self) -> CType:
        """Parse ``enum`` with an optional tag and optional enumerator list.

        C makes each enumerator an ``int`` constant in the ordinary namespace,
        and an unadorned enumeration compatible with ``int``, so the type here
        is simply ``int``. Values continue from the previous enumerator unless
        one is given explicitly.
        """

        keyword = self.take()  # 'enum'
        # As for `struct`: a decoration may sit between the keyword and the tag.
        self.skip_decorations()
        tag: str | None = None
        if self.token.kind == "identifier" and self.token.value not in _RESERVED:
            tag = str(self.take().value)
        # `enum Color : unsigned char {`, which C23 took from C++: the type one
        # is kept as, and with it what a value put in one is cut to.
        kept: "CType | None" = None
        if self.at(":") and self.tokens[self.index + 1].kind == "identifier":
            self.take(":")
            kept = self.type_specifier()
            if not isinstance(kept, IntegerType):
                self.error(f"an enum is kept as an integer type, not {kept}", keyword)
        if not self.at("{"):
            if tag is None:
                self.error("an anonymous enum needs a body", keyword)
            if tag not in self.enum_tags:
                self.error(f"enum {tag} has not been defined", keyword)
            return self.enum_tags[tag]
        self.take("{")
        next_value = 0
        while not self.accept("}"):
            if self.token.kind == "eof":
                self.error("unterminated enum body", keyword)
            name_token = self.identifier()
            name = str(name_token.value)
            if name in self.enumerators:
                self.error(f"duplicate enumerator {name!r}", name_token)
            if self.accept("="):
                value_token = self.token
                next_value = ConstantEvaluator(self.filename, self.constants_here()).value(
                    self.assignment_expression()
                )
                # A flag enum's "all bits" entry is written 0xffffffff, which
                # is past the signed range and which every real compiler
                # takes - C23 says so outright, and the ones before it took
                # it anyway. Kept as the int of the same bits, because what a
                # value like this is for is masking, and the bits are what
                # masking reads.
                if kept is None and not -(1 << 31) <= next_value < (1 << 32):
                    self.error(
                        "an enumerator must fit in an int, signed or unsigned",
                        value_token,
                    )
                if kept is None and next_value >= (1 << 31):
                    next_value -= 1 << 32
            if kept is not None:
                bits = kept.size * 8 if kept is not BOOL else 1
                low = -(1 << (bits - 1)) if kept.signed else 0
                if not low <= next_value < low + (1 << bits):
                    self.error(f"enumerator {name!r} does not fit in {kept}", name_token)
            held = next_value if kept is None else _KeptAs(next_value, kept)
            self.enumerators[name] = held
            if any(name in layer for layer in self.settled):
                self.settled[-1][name] = held
            next_value += 1
            if not self.accept(","):
                self.take("}")
                break
        if tag is not None:
            self.enum_tags[tag] = kept or INT
        return kept or INT

    def typedef_declaration(self) -> None:
        """Record ``typedef <type> <name>;`` for the rest of this unit."""

        marked = self.alignment_marked()
        if marked is not None:
            self.alignments_marked[marked[0]] = marked[1]
            return
        keyword = self.take()  # 'typedef'
        base = self.type_specifier()
        while True:
            name_token = self.token
            if (
                name_token.kind == "identifier"
                and str(name_token.value) in _PLATFORM_TYPE_NAMES
            ):
                self.platform_type_redeclared(base, name_token)
                if not self.accept(","):
                    break
                continue
            ctype, name = self.declarator_of_known_size(base)
            if not name:
                self.error("a typedef needs a name", keyword)
            existing = self.typedefs.get(name)
            if existing is not None and existing != ctype:
                # `typedef struct _BLOB {...} BLOB, *LPBLOB;` after <wtypes.h>'s
                # own: the second declarator is a pointer to the same shape,
                # and the base is rebound to the type already there so every
                # declarator after the first builds on it.
                if (
                    isinstance(existing, PointerType)
                    and isinstance(ctype, PointerType)
                    and _same_shape(existing.target, ctype.target)
                ):
                    ctype = existing
                elif _same_shape(existing, ctype):
                    if base is ctype:
                        base = existing
                    # Two spellings of one struct: a WebView2 shim's `typedef
                    # struct __webview2_rect { long left; ... } RECT;` beside
                    # <windows.h>'s `tagRECT`. Same members, same offsets,
                    # same size - the tag is the whole of the difference, so
                    # the new tag becomes another name for the type already
                    # there, and a pointer to either is a pointer to both.
                    # A struct of a different shape is still refused: that
                    # one would lay the program out two ways.
                    if isinstance(ctype, StructType) and ctype.name:
                        self.struct_tags[ctype.name] = existing
                    ctype = existing
                elif existing != ctype:
                    self.error(
                        f"{name!r} is already a different type", name_token
                    )
            self.typedefs[name] = ctype
            if not self.accept(","):
                break
        self.take(";")

    def platform_type_redeclared(self, ctype: CType, name_token: Token) -> None:
        """Read ``typedef unsigned short wchar_t;`` and check it agrees.

        C spells these three as typedefs a platform supplies rather than as
        keywords, so a library header is entitled to supply its own - and a
        published C runtime does, in the one file every other header of the
        set includes. py2bin has them as keywords, which is what makes a wide
        literal come out the right width without a header being read at all,
        so there is nothing here to record: the name already means this.

        What is worth checking is whether it means the *same* thing. A header
        that made ``wchar_t`` four bytes where py2bin makes it two would be
        describing a different program from the one that gets compiled, and
        nothing downstream would notice - so that is refused by name, and the
        agreeing case is read and dropped.
        """

        name = str(name_token.value)
        mine = wchar_for(self.target) if name == "wchar_t" else _PLATFORM_TYPE_NAMES[name]
        self.index += 1
        if not isinstance(ctype, IntegerType) or (
            ctype.size,
            ctype.signed,
        ) != (mine.size, mine.signed):
            self.error(
                f"this definition gives {name!r} the type {ctype}, and here it "
                f"is {mine.size} bytes and "
                f"{'signed' if mine.signed else 'unsigned'}. py2bin takes the "
                f"width of {name!r} from the target rather than from a header, "
                f"so a definition that disagrees would describe a different "
                f"program from the one that is compiled",
                name_token,
            )

    def struct_specifier(self, is_union: bool) -> "StructType":
        """Parse ``struct``/``union`` with an optional tag and optional body.

        A tag names one type for the whole translation unit, so ``struct T *``
        inside ``struct T`` refers to the same object being defined. A tag with
        no body is a forward declaration: the type stays incomplete, which is
        what lets a pointer to it exist while ``sizeof`` and member access are
        still rejected.
        """

        # `_Alignas(16) struct { ... } m;` is asked of `m`, and not of the type.
        asked_of_the_object = self.object_alignment
        self.object_alignment = 0
        if asked_of_the_object >= self.requested_alignment:
            self.requested_alignment = 0
        keyword = self.take()  # 'struct' or 'union'
        # `struct __attribute__((packed)) T` and `struct __declspec(align(8))
        # T` - which is where both compilers write the one that decides
        # layout. Read as part of the specifier list only, the decoration was
        # taken for the tag and the real tag became a syntax error.
        self.skip_decorations()
        whole_alignment = self.requested_alignment
        self.requested_alignment = 0
        tag: str | None = None
        if self.token.kind == "identifier" and self.token.value not in _RESERVED:
            tag = str(self.take().value)
        if tag is not None and tag in self.struct_tags:
            struct = self.struct_tags[tag]
            if struct.is_union != is_union:
                self.error(
                    f"{tag!r} was declared as a "
                    f"{'union' if struct.is_union else 'struct'}",
                    keyword,
                )
        else:
            struct = StructType(tag, is_union)
            if tag is not None:
                self.struct_tags[tag] = struct
        if not self.at("{"):
            if tag is None:
                self.error("an anonymous struct needs a body", keyword)
            self.object_alignment = 0
            self.requested_alignment = max(self.requested_alignment, asked_of_the_object)
            return struct
        again = None
        if struct.members is not None:
            # Defined twice. py2bin pastes the headers itself rather than
            # letting an include guard do it, so one file can arrive by two
            # routes - a branching header preprocessed on its own, and the
            # same header read again for its macros. An identical repeat
            # says nothing new and is the same declaration; one that differs
            # is a real disagreement and is still reported.
            again = struct
            struct = StructType(tag, is_union)
        self.take("{")
        members: "list[tuple[str, CType] | tuple[str, CType, int]]" = []
        alignments: dict[str, int] = {}
        asked_for: "dict[str, int]" = {}
        seen: set[str] = set()
        while not self.accept("}"):
            if self.token.kind == "eof":
                self.error("unterminated struct body", keyword)
            member_start = self.token
            marked = self.alignment_marked()
            if marked is not None:
                if marked[0]:
                    asked_for[marked[0]] = marked[1]
                else:
                    whole_alignment = max(whole_alignment, marked[1])
                continue
            self.requested_alignment = self.object_alignment = 0
            base = self.type_specifier()
            if self.at(";") and isinstance(base, StructType) and base.name is None:
                # `union { ... };` with no name of its own. Laid out as one
                # member so its size and alignment count, and looked through
                # by `member` so its members are reachable without it.
                if base.members is None:
                    self.error("an anonymous member needs a body", member_start)
                members.append((f"{_ANONYMOUS_MEMBER}{len(members)}", base))
                self.take(";")
                continue
            while True:
                name_token = self.token
                if self.at(":"):
                    # `unsigned int : 3;` - an unnamed bitfield, which pads and
                    # is not reachable. It still takes its bits.
                    self.take(":")
                    width = self.bitfield_width(base, "", member_start)
                    members.append(
                        (f"{_UNNAMED_BITFIELD}{len(members)}", base, width)
                    )
                    if not self.accept(","):
                        break
                    continue
                ctype, member_name = self.declarator_of_known_size(base)
                if self.at(":"):
                    self.take(":")
                    width = self.bitfield_width(ctype, member_name, name_token)
                    if member_name in seen:
                        self.error(f"duplicate member {member_name!r}", name_token)
                    seen.add(member_name)
                    members.append((member_name, ctype, width))
                    if not self.accept(","):
                        break
                    continue
                if member_name in seen:
                    self.error(
                        f"duplicate member {member_name!r}", name_token
                    )
                if isinstance(ctype, StructType) and ctype.members is None:
                    self.error(
                        f"member {member_name!r} has incomplete type {ctype}",
                        member_start,
                    )
                if isinstance(ctype, VoidType):
                    self.error(f"member {member_name!r} cannot be void", member_start)
                if isinstance(ctype, FunctionType):
                    # C has no member of function type. Without this the member
                    # would be laid out with a size of zero and silently alias
                    # whatever followed it.
                    self.error(
                        f"member {member_name!r} has function type {ctype}; C has "
                        f"no such member. Write '{ctype.result} (*{member_name})"
                        "(...)' for a pointer to a function",
                        member_start,
                    )
                if isinstance(ctype, ArrayType) and size_of(ctype) is None:
                    self.error(
                        f"member {member_name!r} has the incomplete type {ctype}",
                        member_start,
                    )
                seen.add(member_name)
                members.append((member_name, ctype))
                asked = max(self.requested_alignment, asked_for.get(member_name, 0))
                if asked:
                    alignments[member_name] = asked
                if not self.accept(","):
                    break
            self.take(";")
        self.requested_alignment = self.object_alignment = 0
        if not members:
            self.error("an empty struct has no size in C", keyword)
        for field, spans, declared in lay_out(
            struct, members, self.pack, alignments, whole_alignment
        ):
            self.error(
                f"the bitfield {field!r} is packed across {spans} bytes but is "
                f"declared {declared} wide, and py2bin reads a bitfield with a "
                f"single load of its declared type. Give it a wider type, or "
                f"order the members so it does not straddle one.",
                keyword,
            )
        if struct.name in self.spares:
            struct.spares = True
        if again is not None:
            if again.members != struct.members:
                self.error(
                    f"{again} is defined twice, and the two do not agree: "
                    f"the first holds {len(again.members or ())} member(s) "
                    f"and this one {len(struct.members or ())}",
                    keyword,
                )
            return again
        self.object_alignment = 0
        self.requested_alignment = max(self.requested_alignment, asked_of_the_object)
        return struct

    def bitfield_width(self, ctype: CType, name: str, token: Token) -> int:
        """The `: 3` on a member: how many bits of its storage unit it takes."""

        spelled = ConstantEvaluator(self.filename, self.constants_here()).value(
            self.assignment_expression()
        )
        held = size_of(ctype)
        if not isinstance(ctype, IntegerType) or held is None:
            self.error(
                f"a bitfield has to have an integer type, and {name or 'this one'} "
                f"is declared {ctype}",
                token,
            )
        if spelled < 0 or spelled > held * 8:
            self.error(
                f"a bitfield of {ctype} holds between 0 and {held * 8} bits, "
                f"and {name or 'this one'} asks for {spelled}",
                token,
            )
        if spelled == 0 and name:
            self.error(
                "only an unnamed bitfield may be zero bits wide; that is what "
                "says the next one starts a new storage unit",
                token,
            )
        return spelled

    def type_specifier(self) -> CType:
        """Parse a declaration specifier list into one type."""

        start = self.token
        words: list[str] = []
        base: CType | None = None
        while self.token.kind == "identifier":
            name = str(self.token.value)
            if name in {"struct", "union"} and base is None and not words:
                base = self.struct_specifier(name == "union")
                continue
            if name == "enum" and base is None and not words:
                base = self.enum_specifier()
                continue
            if name in _IGNORED_SPECIFIERS:
                self.index += 1
                continue
            if name in _DECORATIONS:
                self.skip_decorations()
                continue
            if name in _UNSUPPORTED_KEYWORDS:
                self.error(_UNSUPPORTED_KEYWORDS[name])
            if name in _QUALIFIERS:
                self.index += 1
                continue
            if name in _TYPE_KEYWORDS:
                if words and name in _PLATFORM_TYPE_NAMES:
                    # `typedef unsigned short wchar_t;`, which is what a C
                    # library header writes: C has no `wchar_t` keyword, only
                    # a typedef the platform supplies, and a header that
                    # supplies its own is writing ordinary C. Nothing
                    # combines with a word already gathered - there is no
                    # `unsigned short wchar_t` type - so the name here is the
                    # one being declared, and it is left for the declarator.
                    break
                words.append(name)
                self.index += 1
                continue
            if base is None and not words and name in self.typedefs:
                base = self.typedefs[name]
                self.index += 1
                continue
            if base is None and not words and name in _OPAQUE_NAMES:
                base = OpaqueType(name)
                self.index += 1
                continue
            break
        if words:
            if base is not None:
                self.error("conflicting type specifiers", start)
            key = tuple(words)
            rejection = _REJECTED_COMBINATIONS.get(key) or _REJECTED_COMBINATIONS.get(
                tuple(sorted(key))
            )
            if rejection is not None:
                self.error(rejection, start)
            if key == ("wchar_t",):
                resolved = wchar_for(self.target)
            else:
                resolved = _SPECIFIER_COMBINATIONS.get(key)
                if resolved is None:
                    resolved = _SPECIFIER_COMBINATIONS.get(tuple(sorted(key)))
                if resolved is LONG:
                    resolved = long_for(self.target)
                elif resolved is ULONG:
                    resolved = ulong_for(self.target)
            if resolved is None:
                self.error(f"unsupported type specifier {' '.join(words)!r}", start)
            base = resolved
        if base is None:
            self.error(f"expected a type name, found {self.describe(start)}", start)
        return base

    def skip_declspec(self) -> None:
        """Read `__declspec(...)` and drop it - except where it decides layout.

        What a generated COM header puts in one is `selectany`, `novtable`,
        `uuid` and `xfg_virtual`: a linkage hint for a definition repeated
        across translation units, two optimisation hints, and a GUID that the
        same header also writes out as an ordinary constant. None of them
        changes a byte of what is emitted here, and a single translation unit
        has no linkage to choose anyway.

        `align` does change layout, so it is refused rather than dropped.
        Quietly ignoring it would move every member after it and the program
        would run and be wrong, which is the failure worth the most care.
        """

        keyword = self.take()  # '__declspec'
        if not self.at("("):
            self.error("__declspec takes a parenthesised attribute", keyword)
        depth = 0
        while True:
            if self.token.kind == "eof":
                self.error("unterminated __declspec", keyword)
            if self.at("("):
                depth += 1
            elif self.at(")"):
                depth -= 1
            elif self.token.kind == "identifier" and self.token.value == "align":
                # `align(8)` decides where every member after it sits, so it
                # is kept and honoured where the struct is laid out.
                self.note_alignment(self.token)
            self.index += 1
            if depth == 0:
                return

    def skip_attribute(self) -> None:
        """Read `__attribute__((...))` and drop it - except where it decides layout.

        The same rule `__declspec` gets, and for the same reason. Almost
        everything written in one is about how a function may be called or
        warned about, none of which changes a byte emitted here. `packed` and
        `aligned` do change where every member after them sits, so they are
        refused by name: a struct built to a different shape than the one
        written would run and be wrong, with nothing to say so.
        """

        keyword = self.take()  # '__attribute__'
        if not self.at("("):
            self.error("__attribute__ takes a parenthesised list", keyword)
        depth = 0
        while True:
            if self.token.kind == "eof":
                self.error("unterminated __attribute__", keyword)
            if self.at("("):
                depth += 1
            elif self.at(")"):
                depth -= 1
            elif self.token.kind == "identifier" and self.token.value in (
                "aligned",
                "__aligned__",
            ):
                # `aligned(16)`, or bare `aligned` for the widest alignment
                # any type has here, which is 16 on every target py2bin
                # builds for. Kept and honoured where the struct is laid out.
                self.note_alignment(self.token, default=16)
            elif (
                self.token.kind == "identifier"
                and self.token.value in _LAYOUT_ATTRIBUTES
            ):
                self.error(
                    f"__attribute__(({self.token.value})) decides where every "
                    f"member after it sits, and py2bin does not implement it. "
                    f"Dropping it would build a struct of a different shape "
                    f"than the one written, so it is refused instead",
                    self.token,
                )
            self.index += 1
            if depth == 0:
                return

    def note_alignment(self, keyword: Token, default: int = 0) -> None:
        """`align(N)` or `aligned(N)`: remember the strictest asked for so far.

        Only the keyword is read here; the caller's scan moves over the
        parentheses as it does for every other decoration.
        """

        asked = default
        if self.peek().kind == "symbol" and self.peek().value == "(":
            number = self.peek(2)
            if number.kind != "integer":
                self.error(
                    f"{keyword.value} wants a number of bytes", number
                )
            value = number.value
            asked = value if isinstance(value, int) else int(str(value), 0)
        if asked <= 0 or asked & (asked - 1):
            self.error(
                f"{keyword.value}({asked}) is not a power of two", keyword
            )
        self.requested_alignment = max(self.requested_alignment, asked)

    def alignment_specifier(self) -> None:
        """``_Alignas(16)`` or ``_Alignas(double)``: noted like `aligned`."""

        keyword = self.take()  # '_Alignas'
        self.take("(")
        if self.at_type():
            asked = align_of(self.type_name())
        else:
            asked = ConstantEvaluator(self.filename, self.constants_here()).value(
                self.conditional_expression()
            )
        self.take(")")
        self.alignment_asked(asked, keyword)
        self.object_alignment = max(self.object_alignment, asked)

    def alignment_asked(self, asked: int, keyword: Token) -> None:
        if asked < 0 or asked & (asked - 1):
            self.error(f"an alignment of {asked} is not a power of two", keyword)
        self.requested_alignment = max(self.requested_alignment, asked)

    def alignment_marked(self) -> "tuple[str, int] | None":
        """The name and the alignment of a marker the C++ stage wrote here."""

        if not (
            self.token.value == "typedef"
            and self.peek().value == "char"
            and str(self.peek(2).value).startswith(_AN_ALIGNMENT)
        ):
            return None
        self.take()
        ctype, name = self.declarator_of_known_size(self.type_specifier())
        self.take(";")
        return name[len(_AN_ALIGNMENT):], size_of(ctype) or 1

    def skip_decorations(self) -> None:
        """Every `__declspec` and `__attribute__` written here, in a row.

        They are written in more places than a specifier list: after the
        `struct` keyword and before the tag, which is where MSVC and GCC
        both put the one that decides layout, and after a declarator.
        """

        while self.token.kind == "identifier" and self.token.value in _DECORATIONS:
            if self.token.value == "__declspec":
                self.skip_declspec()
            elif self.token.value == "_Alignas":
                self.alignment_specifier()
            else:
                self.skip_attribute()

    def convention_named(self, start: int, end: int) -> "str | None":
        """The calling convention written among these tokens, if one is.

        Only the one Windows declares its API and its interfaces in, and only
        outside any parentheses - where a parameter list or a `__declspec`
        holds words about something else.
        """

        depth = 0
        for token in self.tokens[start:end]:
            if token.value == "(":
                depth += 1
            elif token.value == ")":
                depth -= 1
            elif (
                depth == 0
                and token.kind == "identifier"
                and token.value in _PLATFORM_CONVENTIONS
            ):
                return "__stdcall"
        return None

    def pointer_suffix(self, base: CType) -> CType:
        while True:
            # And before the `*` as well as after it: `int (__cdecl *_PIFV)
            # (void)` is how a C runtime spells a function pointer, and the
            # word stood exactly where the name being declared would be.
            while (
                self.token.kind == "identifier"
                and self.token.value in _IGNORED_SPECIFIERS
            ):
                self.index += 1
            if self.accept("*"):
                base = PointerType(base)
                # A qualifier here belongs to the pointer, and a convention
                # here belongs to the function whose name is about to follow:
                # `void * __cdecl memcpy(...)` is how a C runtime writes every
                # one of its declarations, and py2bin dropped the convention
                # only where a *specifier* may stand - which is before the
                # `*`, not after it. So the word was read as the name and the
                # real name as a syntax error, in the one file every other
                # header of the set includes.
                while self.token.kind == "identifier" and (
                    self.token.value in _QUALIFIERS
                    or self.token.value in _IGNORED_SPECIFIERS
                ):
                    self.index += 1
                continue
            return base

    def declarator(
        self, base: CType, *, abstract: bool = False, optional: bool = False
    ) -> tuple[CType, str]:
        """Parse a full C declarator and return the type it builds, plus its name.

        This is C's real declarator grammar, so ``int (*p)(int)``, ``int
        (*ops[3])(void)`` and ``int *(*f)(char *)`` all read correctly: the
        prefix ``*``s bind loosest, the postfix ``[]`` and ``()`` bind tighter
        and apply left to right, and parentheses regroup. The inner declarator
        is parsed against a hole and the outer type is substituted into it,
        which is exactly what "declaration mirrors use" means.

        ``optional`` accepts either form, which is what a prototype's parameter
        list needs: ``int f(int, int *);`` names nothing, ``int f(int a);`` does.
        ``self.declared_token`` is left holding the token the name came from, so
        a caller can point an error at it, and ``self.declared_parameters``
        the named parameters of the function this declares, if it declares
        one: ``int (*pick(int which))(int)`` is a function of ``which`` that
        returns a pointer to a function of an ``int``, and a definition of
        ``pick`` needs the name ``which``.

        Both are restored after the postfix groups are read, because a
        parameter list is itself a run of declarators and each of them sets
        the same two fields: left alone, an error about ``pick`` pointed at
        its last parameter.
        """

        self.declared_token = self.token
        base = self.pointer_suffix(base)
        if self.at("(") and self.at_nested_declarator():
            self.take("(")
            opened = self.index
            hole = _Hole(self.next_hole())
            inner, name = self.declarator(hole, abstract=abstract, optional=optional)
            name_token = self.declared_token
            parameters = self.declared_parameters
            # `HRESULT (__stdcall *remove)(...)`: the convention is written
            # beside the star, and belongs to the function the star points at.
            convention = self.convention_named(opened, self.index)
            self.take(")")
            outer = self.declarator_suffix(base)
            if convention is not None and isinstance(outer, FunctionType):
                outer = dataclasses.replace(outer, convention=convention)
            if inner == hole:
                # `int (pick)(int which)`: the parentheses regrouped nothing,
                # so the function's own parameter list is the one outside.
                parameters = self.declared_parameters
            self.declared_token = name_token
            self.declared_parameters = parameters
            ctype = _fill(inner, hole, outer)
            self.check_composition(ctype)
            return ctype, name
        name = ""
        if not abstract and not (optional and self.token.kind != "identifier"):
            self.declared_token = self.token
            name = str(self.identifier().value)
        name_token = self.declared_token
        ctype = self.declarator_suffix(base)
        self.declared_token = name_token
        return ctype, name

    def declarator_of_known_size(self, base: CType) -> "tuple[CType, str]":
        """A declarator in which every array bound has to be a constant."""

        self.constant_bounds += 1
        try:
            return self.declarator(base)
        finally:
            self.constant_bounds -= 1

    def check_composition(self, ctype: CType) -> None:
        """Refuse a derived type C does not have, wherever it was composed.

        ``declarator_suffix`` checks each group it applies, but a parenthesised
        declarator is filled in afterwards: ``int (f(void))[3]`` applies the
        ``[3]`` to ``int`` and the ``(void)`` to a hole, and only the fill
        produces a function returning an array. So the whole type is walked
        once it exists.
        """

        if isinstance(ctype, PointerType):
            self.check_composition(ctype.target)
        elif isinstance(ctype, ArrayType):
            if isinstance(ctype.element, FunctionType):
                self.error(f"an array of {ctype.element} is not a type C has")
            self.check_composition(ctype.element)
        elif isinstance(ctype, FunctionType):
            if isinstance(ctype.result, (ArrayType, FunctionType)):
                self.error(f"a function cannot return {ctype.result}")
            self.check_composition(ctype.result)

    def next_hole(self) -> int:
        self.holes += 1
        return self.holes

    def at_nested_declarator(self) -> bool:
        """Whether the ``(`` here regroups a declarator rather than starting a
        parameter list.

        ``int (*p)(void)`` regroups; ``int (void)`` and ``int (int, char *)``
        are parameter lists. The two are told apart by what follows the ``(``:
        a ``*``, another ``(``, or a name that is not a type name can only
        begin a declarator.
        """

        saved = self.index
        self.index += 1
        try:
            if self.at("*") or self.at("("):
                return True
            if self.token.kind != "identifier" or self.token.value in _RESERVED:
                return False
            if not self.at_type():
                return True
            # A type name inside the parentheses, alone: `(NAME)` with the
            # `)` right after it, which a parameter list cannot be - a
            # parameter list of one type is that type *declaring* something,
            # and what is declared here is the name itself. This is how a
            # header that declares the same function type twice reads the
            # second time: `typedef int (OSSL_CALLBACK)(const OSSL_PARAM[],
            # void *)` written again, with OSSL_CALLBACK a type by then.
            # Read as a parameter list it wanted a name after the type and
            # found the closing parenthesis, and OpenSSL's headers say so
            # twice within a few lines of each other.
            self.index += 1
            return self.at(")")
        finally:
            self.index = saved

    def declarator_suffix(self, base: CType) -> CType:
        """Apply a declarator's postfix ``[N]`` and ``(params)`` groups.

        They bind tighter than the prefix ``*``s and apply left to right, so
        ``int a[2][3]`` is an array of 2 arrays of 3 ints and the list is
        applied in reverse.
        """

        suffixes: list[tuple[str, object]] = []
        while True:
            if self.accept("["):
                if self.parameters_being_read and not suffixes:
                    # A parameter written as an array is a pointer, and its
                    # outermost bound is read and dropped (C11 6.7.6.3p7).
                    # So the bound may be anything C allows there: `static
                    # 3`, a qualifier, or another parameter - `int a[n]`.
                    while self.token.kind == "identifier" and self.token.value in (
                        "static", "const", "restrict", "volatile",
                        "__restrict", "__restrict__",
                    ):
                        self.index += 1
                    depth = 1
                    while depth:
                        if self.at("["):
                            depth += 1
                        elif self.at("]"):
                            depth -= 1
                            if not depth:
                                break
                        elif self.token.kind == "eof":
                            self.error("this '[' is never closed")
                        self.index += 1
                    self.take("]")
                    suffixes.append(("array", None))
                    continue
                if self.accept("]"):
                    suffixes.append(("array", None))
                    continue
                length = self.array_length()
                self.take("]")
                suffixes.append(("array", length))
                continue
            if self.at("("):
                suffixes.append(("function", self.parameter_list()))
                continue
            break
        for kind, payload in reversed(suffixes):
            if kind == "array":
                if isinstance(base, FunctionType):
                    self.error(f"an array of {base} is not a type C has")
                if payload is not None and (
                    not isinstance(payload, int) or varies(base)
                ):
                    base = VariableArrayType(base, None, payload)
                else:
                    base = ArrayType(base, payload)  # type: ignore[arg-type]
            else:
                if isinstance(base, (ArrayType, FunctionType)):
                    self.error(f"a function cannot return {base}")
                base = FunctionType(
                    base, tuple(held for held, _spelled in payload)  # type: ignore[union-attr]
                )
        # The group next to the name is applied last, so it is the outermost
        # constructor of the type built here: when that group is a parameter
        # list, the declarator declares a function and these are its own
        # parameters. Set after every parameter's declarator has run, since
        # each of those sets this field for itself.
        self.declared_parameters = (
            tuple(suffixes[0][1])  # type: ignore[arg-type]
            if suffixes and suffixes[0][0] == "function"
            else None
        )
        return base

    def parameter_list(self) -> list[tuple[CType, str]]:
        """``(void)`` or ``(TYPE [name], TYPE [name], ...)`` in a function
        declarator: each parameter's adjusted type, with its name or ``""``."""

        token = self.take("(")
        if self.accept(")"):
            self.error(
                "a function type must state its parameter types; write '(void)' "
                "for a function that takes none. C's empty '()' means the "
                "parameters are UNSPECIFIED, and py2bin will not emit a call it "
                "cannot check",
                token,
            )
        if self.at("void") and self.peek().value == ")":
            self.take("void")
            self.take(")")
            return []
        parameters: list[tuple[CType, str]] = []
        while True:
            if self.at("..."):
                self.error("a variadic function type is not implemented")
            parameter, name = self.declarator(self.type_specifier(), optional=True)
            if isinstance(parameter, ArrayType):
                # A parameter of array type is adjusted to a pointer, and one of
                # function type to a pointer to the function (C11 6.7.6.3p7-8).
                parameter = PointerType(parameter.element)
            elif isinstance(parameter, FunctionType):
                parameter = PointerType(parameter)
            if isinstance(parameter, VoidType):
                self.error("a parameter cannot have type void", token)
            parameters.append((parameter, name))
            if self.accept(")"):
                break
            self.take(",")
        return parameters

    def array_suffix(self, base: CType) -> CType:
        """The ``[N]`` part of a declarator whose name has already been taken."""

        return self.declarator_suffix(base)

    def array_length(self) -> "int | Node":
        """The bound in ``[...]``: a number, or an expression for a later time.

        Inside a function - a block, or a parameter list - a bound that is
        not a constant is a length worked out when the declaration is
        reached, and the expression itself is what comes back. Anywhere else
        C wants a constant and so does this.
        """

        token = self.token
        written = self.assignment_expression()
        try:
            value = ConstantEvaluator(self.filename, self.constants_here()).value(written)
        except CCompileError:
            if self.constant_bounds or not (
                len(self.shadowing) > 1 or self.parameters_being_read
            ):
                raise
            return written
        if value <= 0:
            self.error("an array needs a positive constant length", token)
        return value

    def type_name(self) -> CType:
        """A type in a cast or ``sizeof``: specifiers plus an abstract declarator.

        The abstract declarator is the ordinary one with the name left out, so
        ``int (*)(int)`` -- the type a cast to a function pointer names -- reads
        through exactly the same code that reads ``int (*p)(int)``.
        """

        ctype, _name = self.declarator(self.type_specifier(), abstract=True)
        return ctype

    # --- expressions ---

    def expression(self) -> Node:
        node = self.assignment_expression()
        while self.at(","):
            token = self.take(",")
            node = Comma(token, node, self.assignment_expression())
        return node

    def assignment_expression(self) -> Node:
        node = self.conditional_expression()
        if self.token.kind == "symbol" and self.token.value in _ASSIGNMENTS:
            token = self.take()
            return Assignment(
                token, str(token.value), node, self.assignment_expression()
            )
        return node

    def conditional_expression(self) -> Node:
        node = self.binary_expression(1)
        if self.at("?"):
            token = self.take("?")
            body = self.expression()
            self.take(":")
            return Conditional(token, node, body, self.conditional_expression())
        return node

    def binary_expression(self, minimum: int) -> Node:
        node = self.unary_expression()
        while True:
            if self.token.kind != "symbol":
                return node
            operator = str(self.token.value)
            precedence = _BINARY_PRECEDENCE.get(operator)
            if precedence is None or precedence < minimum:
                return node
            token = self.take()
            right = self.binary_expression(precedence + 1)
            if operator in {"&&", "||"}:
                node = Logical(token, operator, node, right)
            else:
                node = Binary(token, operator, node, right)

    def unary_expression(self) -> Node:
        token = self.token
        if token.kind == "symbol" and token.value in {"++", "--"}:
            self.take()
            return IncDec(token, str(token.value), self.unary_expression(), True)
        if token.kind == "symbol" and token.value in {"+", "-", "!", "~", "*", "&"}:
            self.take()
            return Unary(token, str(token.value), self.unary_expression())
        if token.kind == "identifier" and token.value in ("alignof", "_Alignof"):
            self.take()
            self.take("(")
            ctype = self.type_name()
            self.take(")")
            return AlignofType(token, ctype)
        if token.kind == "identifier" and token.value == "__py2bin_bytes_of":
            # Written by the C++ translator, for a loop over an object's bytes.
            self.take()
            self.take("(")
            if self.at_type():
                asked = BytesOf(token, self.type_name(), None)
            else:
                asked = BytesOf(token, None, self.expression())
            self.take(")")
            return asked
        if token.kind == "identifier" and token.value == "sizeof":
            self.take()
            if self.at("(") and self.at_type_after_parenthesis():
                self.take("(")
                ctype = self.type_name()
                self.take(")")
                if self.at("{"):
                    # `sizeof (int[3]){ 0 }` measures the object.
                    return SizeofExpression(
                        token,
                        self.postfix_expression(
                            CompoundLiteral(token, ctype, self.initializer())
                        ),
                    )
                return SizeofType(token, ctype)
            return SizeofExpression(token, self.unary_expression())
        if self.at("(") and self.at_type_after_parenthesis():
            self.take("(")
            ctype = self.type_name()
            self.take(")")
            if self.at("{"):
                # Not a cast: a cast converts a value and this makes an
                # object. What follows it is whatever may follow an object -
                # `.x`, `[0]` - which a cast would not have bound to.
                return self.postfix_expression(
                    CompoundLiteral(token, ctype, self.initializer())
                )
            return Cast(token, ctype, self.unary_expression())
        return self.postfix_expression()

    def at_type_after_parenthesis(self) -> bool:
        saved = self.index
        self.index += 1
        result = self.at_type()
        self.index = saved
        return result

    def postfix_expression(self, node: "Node | None" = None) -> Node:
        if node is None:
            node = self.primary_expression()
        while True:
            token = self.token
            if self.accept("["):
                offset = self.expression()
                self.take("]")
                node = Index(token, node, offset)
                continue
            if token.kind == "symbol" and token.value in {"++", "--"}:
                self.take()
                node = IncDec(token, str(token.value), node, False)
                continue
            if token.kind == "symbol" and token.value in {".", "->"}:
                self.take()
                member_token = self.identifier()
                node = MemberAccess(
                    token, node, str(member_token.value), token.value == "->"
                )
                continue
            if self.at("("):
                self.take("(")
                arguments: list[Node] = []
                if not self.accept(")"):
                    while True:
                        arguments.append(self.assignment_expression())
                        if self.accept(")"):
                            break
                        self.take(",")
                node = CallThrough(token, node, arguments)
                continue
            return node

    def primary_expression(self) -> Node:
        token = self.token
        if token.kind == "integer":
            self.take()
            if token.encoding:
                # `L'x'` has type wchar_t, `u'x'` char16_t, `U'x'` char32_t -
                # not int, which is what an unprefixed one has.
                return IntLiteral(
                    token, int(token.value), _WIDE_CHAR_TYPES.get(
                        token.encoding, wchar_for(self.target)
                    ) if token.encoding != "L" else wchar_for(self.target),
                )
            return IntLiteral(
                token,
                int(token.value),
                _literal_type(token, self.filename, self.target),
            )
        if token.kind == "float":
            self.take()
            # An unsuffixed floating constant has type double; 'f' makes it a
            # float, and the lexer already rounded its value to binary32.
            return FloatLiteral(
                token,
                float(token.value),
                {"f": FLOAT, "l": LONG_DOUBLE}.get(token.suffix, DOUBLE),
            )
        if token.kind == "string":
            self.take()
            kind = token.encoding
            if kind in ("", "u8"):
                data = bytes(token.value)  # type: ignore[arg-type]
                while self.token.kind == "string":  # adjacent ones concatenate
                    if self.token.encoding not in ("", "u8"):
                        self.error(
                            "a plain string literal joined to a wide one; C "
                            "leaves what that means undefined, so py2bin will "
                            "not choose",
                            self.token,
                        )
                    data += bytes(self.take().value)  # type: ignore[arg-type]
                return StringLiteral(token, data, kind)
            points = tuple(token.value)  # type: ignore[arg-type]
            while self.token.kind == "string":
                if self.token.encoding != kind:
                    self.error(
                        f"a {kind or 'plain'} string literal joined to a "
                        f"{self.token.encoding or 'plain'} one; C leaves what "
                        "that means undefined, so py2bin will not choose",
                        self.token,
                    )
                points += tuple(self.take().value)  # type: ignore[arg-type]
            return StringLiteral(token, points, kind)
        if token.kind == "identifier":
            if token.value in _UNSUPPORTED_KEYWORDS:
                self.error(_UNSUPPORTED_KEYWORDS[str(token.value)])
            if token.value in _RESERVED:
                self.error(f"unexpected keyword {token.value!r} in an expression")
            name = str(self.identifier().value)
            if self.accept("("):
                arguments: list[Node] = []
                if not self.accept(")"):
                    while True:
                        if name == "va_arg" and len(arguments) == 1:
                            # The second argument names a type, which is where
                            # `va_arg` differs from every other call in C. Read
                            # the way `sizeof(int)` is read.
                            arguments.append(
                                TypeArgument(self.token, self.type_name())
                            )
                        else:
                            arguments.append(self.assignment_expression())
                        if self.accept(")"):
                            break
                        self.take(",")
                return Call(token, name, arguments)
            return Identifier(token, name)
        if self.accept("("):
            node = self.expression()
            self.take(")")
            return node
        self.error(f"expected an expression, found {self.describe(token)}")

    # --- statements ---

    def compound_statement(self) -> Compound:
        token = self.take("{")
        body: list[Node] = []
        # A block of its own, so a name declared inside it goes back to
        # meaning its type on the way out.
        self.shadowing.append(set())
        self.settled.append({})
        try:
            while not self.accept("}"):
                if self.token.kind == "eof":
                    self.error("unterminated block")
                body.append(self.statement())
        finally:
            self.shadowing.pop()
            self.settled.pop()
        return Compound(token, body)

    def statement(self) -> Node:
        token = self.token
        if self.at("{"):
            return self.compound_statement()
        if token.kind == "identifier" and token.value == "typedef":
            self.typedef_declaration()
            return Declaration(token, [])
        if (
            token.kind == "identifier"
            and token.value in {"struct", "union", "enum"}
            and self.declares_type_only()
        ):
            self.type_specifier()
            self.take(";")
            return Declaration(token, [])
        if self.at_type():
            return self.declaration_statement()
        if token.kind == "identifier":
            keyword = str(token.value)
            if keyword == "if":
                self.take()
                self.take("(")
                test = self.expression()
                self.take(")")
                body = self.statement()
                alternative = self.statement() if self.accept("else") else None
                return If(token, test, body, alternative)
            if keyword == "while":
                self.take()
                self.take("(")
                test = self.expression()
                self.take(")")
                return While(token, test, self.statement())
            if keyword == "do":
                self.take()
                body = self.statement()
                self.take("while")
                self.take("(")
                test = self.expression()
                self.take(")")
                self.take(";")
                return DoWhile(token, body, test)
            if keyword == "for":
                return self.for_statement()
            if keyword == "switch":
                self.take()
                self.take("(")
                control = self.expression()
                self.take(")")
                return Switch(token, control, self.statement())
            if keyword == "break":
                self.take()
                self.take(";")
                return Break(token)
            if keyword == "continue":
                self.take()
                self.take(";")
                return Continue(token)
            if keyword == "return":
                self.take()
                if self.accept(";"):
                    return Return(token, None)
                value = self.expression()
                self.take(";")
                return Return(token, value)
            if keyword == "goto":
                self.take()
                name = str(self.identifier().value)
                self.take(";")
                return Goto(token, name)
            if keyword == "case":
                self.take()
                value = self.conditional_expression()
                try:
                    # Here, where it is known what a name in it means.
                    value = IntLiteral(
                        value.token,
                        ConstantEvaluator(
                            self.filename, self.constants_here()
                        ).value(value),
                        LLONG,
                    )
                except CCompileError:
                    pass  # said where the label is written out
                self.take(":")
                return Labeled(token, "case", value, self.labeled_body())
            if keyword == "default":
                self.take()
                self.take(":")
                return Labeled(token, "default", None, self.labeled_body())
            if self.peek().value == ":" and self.peek().kind == "symbol":
                name = str(self.identifier().value)
                self.take(":")
                return Labeled(token, "label", name, self.labeled_body())
        if self.accept(";"):
            return ExpressionStatement(token, None)
        expression = self.expression()
        self.take(";")
        return ExpressionStatement(token, expression)

    def labeled_body(self) -> Node | None:
        """The statement a label introduces, which may be absent before '}'."""

        if self.at("}"):
            return None
        return self.statement()

    def declaration_statement(self) -> Declaration:
        token = self.token
        # `static int n = 0;` - one object, initialised once, named only
        # here. Read off before the type, which is where C++ and C both put
        # it and where the type reader would otherwise refuse it.
        stored = False
        self.requested_alignment = self.object_alignment = 0
        while self.token.kind == "identifier" and (
            self.token.value == "static"
            or self.token.value in _IGNORED_SPECIFIERS
            # A decoration may come before the storage class as readily as
            # after it: `__attribute__((unused)) static int f(void)` is how
            # GCC's own headers write one, and read as though the storage
            # class had to be first, the `static` after it was reported as
            # being somewhere C does not put it.
            or self.token.value in _DECORATIONS
        ):
            if self.token.value in _DECORATIONS:
                self.skip_decorations()
                continue
            stored = stored or self.token.value == "static"
            self.index += 1
        begins = self.index
        base = self.type_specifier()
        fixed = self.says_const(begins)
        entries: list[tuple[CType, str, object]] = []
        aligned = 0
        while True:
            ctype, name = self.declarator(base)
            initializer: object = None
            if self.accept("="):
                initializer = self.initializer()
            entries.append((ctype, name, initializer))
            aligned = max(
                aligned, self.requested_alignment, self.alignments_marked.pop(name, 0)
            )
            self.settle(name, ctype, initializer if fixed else None)
            # After the declarator and its initializer, which is where C says
            # the name arrives: `path path = path;` reads the *outer* `path`
            # on the right, and only a declaration already finished takes the
            # name from the type.
            self.declares_an_object(name)
            if self.accept(";"):
                break
            self.take(",")
        return Declaration(token, entries, stored, bool(fixed), aligned)

    def initializer(self) -> object:
        if self.at("{"):
            token = self.take("{")
            items: list[object] = []
            if not self.accept("}"):
                while True:
                    items.append(self.designated_initializer())
                    if self.accept("}"):
                        break
                    self.take(",")
                    if self.accept("}"):  # a trailing comma is legal C
                        break
            return (token, items)
        return self.assignment_expression()

    def designated_initializer(self) -> object:
        """One entry of a braced list: a value, or a designator and its value.

        Neither `.` nor `[` can begin an expression in C, so one standing
        where a value goes is a designator and nothing else.
        """

        if not (self.at(".") or self.at("[")):
            return self.initializer()
        token = self.token
        path: "list[str | int]" = []
        while True:
            if self.accept("."):
                path.append(self.identifier().value)
            elif self.accept("["):
                index = ConstantEvaluator(self.filename, self.constants_here()).value(
                    self.conditional_expression()
                )
                if index < 0:
                    self.error("an array designator cannot be negative", token)
                path.append(int(index))
                self.take("]")
            else:
                break
        self.take("=")
        return Designated(token, path, self.initializer())

    def for_statement(self) -> For:
        token = self.take("for")
        self.take("(")
        initializer: Node | None
        # The `for` is a scope of its own in C, so a name its first clause
        # declares goes back to meaning its type after the loop.
        self.shadowing.append(set())
        self.settled.append({})
        try:
            if self.accept(";"):
                initializer = None
            elif self.at_type():
                initializer = self.declaration_statement()
            else:
                initializer = ExpressionStatement(self.token, self.expression())
                self.take(";")
            test = None if self.at(";") else self.expression()
            self.take(";")
            step = None if self.at(")") else self.expression()
            self.take(")")
            return For(token, initializer, test, step, self.statement())
        finally:
            self.shadowing.pop()
            self.settled.pop()

    # --- translation unit ---

    def pragma_pack(self) -> None:
        """`#pragma pack(...)`, handed here as tokens by the preprocessor.

        It caps how far a member may be padded forward, which is how every
        binary format and every platform header describes a layout that is
        not the one the ABI would choose. The forms are the ones MSVC and GCC
        both take: a number, `push`/`pop` with or without one, and nothing at
        all, which goes back to the ABI's own answer.
        """

        marker = self.take()
        given: "list[object]" = []
        if self.accept("("):
            while not self.accept(")"):
                if self.token.kind == "eof":
                    self.error("#pragma pack is not closed", marker)
                item = self.take()
                if item.value != ",":
                    given.append(item.value)
        self.accept(";")
        words = [one for one in given if isinstance(one, str)]
        numbers = [one for one in given if isinstance(one, int)]
        if "show" in words:
            return
        if "pop" in words:
            self.pack = self.pack_stack.pop() if self.pack_stack else None
            if numbers:
                self.pack = self.checked_pack(numbers[-1], marker)
            return
        if "push" in words:
            self.pack_stack.append(self.pack)
            if numbers:
                self.pack = self.checked_pack(numbers[-1], marker)
            return
        if not given:
            # `#pragma pack()` goes back to what the ABI says.
            self.pack = None
            return
        if numbers:
            self.pack = self.checked_pack(numbers[-1], marker)
            return
        self.error(
            f"py2bin does not know what `#pragma pack` means with "
            f"{', '.join(str(one) for one in given)}; it takes a number, "
            f"`push`, `pop`, or nothing",
            marker,
        )

    def checked_pack(self, value: object, token: Token) -> int:
        """The alignment a pack directive named, which C says is a power of two."""

        if not isinstance(value, int) or value <= 0 or value & (value - 1):
            self.error(
                f"#pragma pack takes a power of two, not {value!r}", token
            )
        if value > 16:
            self.error(
                f"#pragma pack({value}) is wider than any alignment py2bin "
                f"gives a type, so it would change nothing; py2bin says so "
                f"rather than accepting a number it cannot honour",
                token,
            )
        return int(value)

    def translation_unit(self) -> TranslationUnit:
        while self.token.kind != "eof":
            if self.token.kind == "identifier" and self.token.value == _PACK_MARKER:
                self.pragma_pack()
                continue
            if self.token.kind == "identifier" and self.token.value == _OWNING_MARKER:
                self.index += 1
                named = str(self.identifier().value)
                copies = str(self.identifier().value)
                assigns = str(self.identifier().value)
                self.owning[named] = (copies, assigns)
                self.take(";")
                continue
            if self.token.kind == "identifier" and self.token.value == _SPARES_MARKER:
                self.index += 1
                self.spares.add(str(self.identifier().value))
                self.take(";")
                continue
            if self.token.kind == "identifier" and self.token.value == _BUILDS_MARKER:
                self.index += 1
                named = str(self.identifier().value)
                self.builds[named] = str(self.identifier().value)
                self.take(";")
                continue
            if self.token.kind == "identifier" and self.token.value == _MOVES_MARKER:
                self.index += 1
                named, move, over, sure, passed = (
                    str(self.identifier().value) for _each in range(5)
                )
                self.moves[named] = (move, over, sure == "sure", passed)
                self.take(";")
                continue
            if self.token.kind == "identifier" and self.token.value == _TAKING_MARKER:
                self.index += 1
                named = str(self.identifier().value)
                places, _mark, ahead = str(self.identifier().value)[2:].partition("z")
                self.taking.setdefault(named, []).append((
                    tuple(int(one) for one in places.split("_")),
                    int(ahead) if ahead else None,
                    str(self.identifier().value),
                ))
                self.take(";")
                continue
            if self.accept("extern"):
                self.extern_prototype()
                continue
            # A struct or union definition with no declarator introduces a type
            # and nothing else: `struct P { int x; };`
            if self.token.kind == "identifier" and self.token.value == "typedef":
                self.typedef_declaration()
                continue
            if (
                self.token.kind == "identifier"
                and self.token.value in {"struct", "union", "enum"}
                and self.declares_type_only()
            ):
                self.type_specifier()
                self.take(";")
                continue
            self.external_declaration()
        self.bind_libraries()
        return TranslationUnit(
            self.functions,
            self.externs,
            self.enumerators,
            self.globals,
            self.library_symbols,
            self.declared_elsewhere,
            extern_parameters=self.extern_parameters,
            owning=dict(self.owning),
            builds=dict(self.builds),
            moves=dict(self.moves),
            taking=dict(self.taking),
            copiers={
                each: (tag, position == 0)
                for tag, pair in self.owning.items()
                for position, each in enumerate(pair)
            },
            wholly_placed=tuple(
                dict.fromkeys(
                    str(one.value)[: -len(_ALL_IN_PLACE)]
                    for one in self.tokens
                    if one.kind == "identifier"
                    and str(one.value).endswith(_ALL_IN_PLACE)
                )
            )
            if self.owning
            else (),
        )

    def names_called(self) -> "set[str]":
        """Every function name this unit actually calls, found once.

        Read off the bodies rather than tracked as they are parsed, because
        a call may be written above the declaration it names and C does not
        mind.
        """

        if self._names_called is None:
            found: "set[str]" = set()
            pending: "list[object]" = [
                function.body
                for function in self.functions.values()
                if function.body is not None
            ]
            # Each object once. A body's tree is a tree, but the types hung
            # off its declarations are a graph, and a cyclic one: a struct's
            # members name types that name the struct. Walked without
            # remembering what it had seen, this never finished on a unit
            # that held one - the work list grew by a million entries a
            # second for three hours, and then the kernel ended it. The
            # walker above this one has always kept a set; this one is the
            # same walk and keeps the same set.
            seen: "set[int]" = set()
            while pending:
                node = pending.pop()
                if isinstance(node, (list, tuple)):
                    pending.extend(node)
                    continue
                if not dataclasses.is_dataclass(node) or id(node) in seen:
                    continue
                seen.add(id(node))
                if isinstance(node, Call):
                    found.add(node.name)
                for field in dataclasses.fields(node):
                    if field.name == "token":
                        continue
                    pending.append(getattr(node, field.name))
            self._names_called = found
        return self._names_called

    def bind_libraries(self) -> None:
        """Bind each undefined function a named library is claimed to hold.

        py2bin has no linker, so a function this unit declares and never
        defines is normally a mistake worth reporting. Where the program has
        named the library it lives in, it is not a mistake: it is an import,
        and the shape of the call is read off the prototype the program
        wrote - which is the same thing a linker reads out of an import
        library, said in the source instead.
        """

        if not self.libraries:
            return
        for name, function in self.functions.items():
            if function.body is not None or name in self.externs:
                continue
            library = self.library_for(name, function)
            if library is None:
                continue
            unloadable = _not_loadable_on(library, self.target)
            if unloadable is not None and name in self.names_called():
                # The same program built for the other machine with the same
                # command: `--library libcrypto-3-x64.dll` on a darwin build
                # went into an LC_LOAD_DYLIB, the build said "done", and dyld
                # refused the program at launch. Only where something calls
                # the function - a library nothing is taken from is not
                # written into the image at all.
                self.error(
                    f"{name}() is to be imported from {library}, {unloadable}",
                    function.token,
                )
            # An aggregate by value is the one shape where py2bin's own call
            # convention and the platform's disagree and both sides are real:
            # py2bin hands over an address because it links nothing it did not
            # compile, while somebody else's shipped library was built to the
            # platform ABI and expects the object's own words in registers.
            # Left to fall through, this became "declared but never defined",
            # which points at the wrong thing entirely.
            travelling = [held for held, _spelled in function.parameters]
            travelling.append(function.result)
            aggregate = next(
                (held for held in travelling if isinstance(held, StructType)), None
            )
            if aggregate is not None and name in self.names_called():
                # Only where something calls it. A vendor's header declares
                # every entry point the library has and a program uses a
                # handful, so refusing at the declaration turned one unused
                # prototype into a whole build that would not run - and there
                # is nothing wrong with declaring a function nobody calls.
                self.error(
                    f"{name}() is an import from {library}, and it passes or "
                    f"answers {aggregate} by value; py2bin passes an aggregate "
                    "as the address of the object, which is not what a library "
                    "built to this platform's own ABI reads. Declare the import "
                    "with a pointer parameter, or wrap it on the other side",
                    function.token,
                )
            single = next(
                (
                    held
                    for held in travelling
                    if isinstance(held, FloatingType) and held.size == 4
                ),
                None,
            )
            if single is not None and name in self.names_called():
                # The other shape the platform and py2bin disagree on. Every
                # floating value here is carried as a double, and a call
                # hands one over as a double; a `float` parameter or result
                # is the same register holding four bytes of single
                # precision, which is a different number. Left to fall
                # through this too became "declared but never defined".
                self.error(
                    f"{name}() is an import from {library}, and it passes or "
                    f"answers a {single} by value; py2bin hands an import "
                    "every floating value as a double and reads one back as "
                    "a double, and a float travels in the same register at "
                    "half the width. Wrap it on the other side in a function "
                    "that takes and returns double",
                    function.token,
                )
            kinds = tuple(
                _abi_kind(held) for held, _spelled in function.parameters
            )
            if any(kind is None for kind in kinds):
                continue
            result = _abi_kind(function.result, result=True)
            if result is None:
                continue
            self.library_symbols[name] = (name, kinds, result)
            self.externs[name] = function.result
            self.extern_parameters[name] = tuple(
                held for held, _spelled in function.parameters
            )
            self.symbol_libraries[name] = library

    def library_for(self, name: str, function) -> "str | None":
        """Which named library claims that symbol, if any.

        One that says it has the function does. One that says nothing may
        have any function at all, so it is only asked for what the system
        itself does not have: `--library libcrypto-3-x64.dll` on a program
        with sockets is not a claim that libcrypto holds `WSAStartup`. And
        two that say nothing leave no way to tell, which is for the program
        to settle and not for the order they were written in.
        """

        silent = []
        for library, claimed in self.libraries:
            if name in claimed:
                return library
            if not claimed:
                silent.append(library)
        if not silent or self.is_the_systems(name, function):
            return None
        if len(silent) > 1 and name in self.names_called():
            self.error(
                f"{name}() may be in {' or in '.join(silent)}, and none could "
                f"be asked; say which with --library {silent[0]}:{name}",
                function.token,
            )
        return silent[0]

    def is_the_systems(self, name: str, function) -> bool:
        """Whether this is a function the system has, declared as it is there."""

        if name not in _CABI_SYMBOLS or not of_the_system(name, self.target):
            return False
        signature = _CABI_SYMBOLS[name][1]
        declared = [held for held, _spelled in function.parameters]
        return (
            len(declared) == len(signature)
            and all(map(_matches_abi, declared, signature))
            and _matches_abi(function.result, _CABI_RESULTS[name], result=True)
        )

    def declares_type_only(self) -> bool:
        """Whether a struct/union specifier is followed straight by ``;``.

        Scans ahead without consuming: `struct P { ... };` declares a type,
        while `struct P p;` and `struct P f(void)` declare an object or a
        function and must go through the normal path.
        """

        index = self.index + 1
        # Past any decoration written between the keyword and the tag, which
        # is where both compilers put the one that decides layout. Counted as
        # though it were the tag, `struct __declspec(novtable) Q { ... };`
        # looked like `struct TAG NAME` and the `;` after the body was
        # reported as a missing name.
        while (
            index < len(self.tokens)
            and self.tokens[index].kind == "identifier"
            and self.tokens[index].value
            in _DECORATIONS
        ):
            index += 1
            depth = 0
            while index < len(self.tokens):
                value = self.tokens[index].value
                if value == "(":
                    depth += 1
                elif value == ")":
                    depth -= 1
                index += 1
                if depth == 0:
                    break
        if (
            index < len(self.tokens)
            and self.tokens[index].kind == "identifier"
            and self.tokens[index].value not in _RESERVED
        ):
            index += 1
        if (
            # The type an enum is kept as: `enum Color : unsigned char {`.
            self.token.value == "enum"
            and index < len(self.tokens)
            and self.tokens[index].value == ":"
        ):
            index += 1
            while index < len(self.tokens) and self.tokens[index].kind == "identifier":
                index += 1
        if index < len(self.tokens) and self.tokens[index].value == "{":
            depth = 0
            while index < len(self.tokens):
                value = self.tokens[index].value
                if value == "{":
                    depth += 1
                elif value == "}":
                    depth -= 1
                    if depth == 0:
                        index += 1
                        break
                index += 1
        return index < len(self.tokens) and self.tokens[index].value == ";"

    def external_declaration(self) -> None:
        """One file-scope declaration: a function, or an object.

        A plain ``TYPE *... name (`` is a function declaration or definition and
        keeps its own path, because that path also needs the parameter NAMES.
        Everything else -- including ``int (*handler)(int);``, whose declarator
        also contains a parameter list -- is an object. ``static`` is accepted
        and ignored here: it limits linkage, and a single translation unit with
        no linker has no linkage to limit.
        """

        started = self.index
        self.requested_alignment = self.object_alignment = 0
        while self.token.kind == "identifier" and (
            self.token.value == "static"
            or self.token.value in _IGNORED_SPECIFIERS
            # A decoration may come before the storage class as readily as
            # after it: `__attribute__((unused)) static int f(void)` is how
            # GCC's own headers write one, and read as though the storage
            # class had to be first, the `static` after it was reported as
            # being somewhere C does not put it.
            or self.token.value in _DECORATIONS
        ):
            if self.token.value in _DECORATIONS:
                self.skip_decorations()
                continue
            self.take()
        base = self.type_specifier()
        fixed = self.says_const(started)
        if self.at_function_declarator():
            declared = self.pointer_suffix(base)
            name_token = self.identifier()
            self.function_definition(
                declared,
                name_token,
                # `HRESULT __stdcall Invoke(...)`, wherever in front of the
                # name the word was put.
                self.convention_named(started, self.index - 1),
            )
            return
        self.object_declaration(base, fixed)

    def says_const(self, begins: int) -> bool:
        """Whether the specifiers read since `begins` had a `const`."""

        read = {token.value for token in self.tokens[begins: self.index]}
        return "const" in read and "volatile" not in read

    def settle(self, name: str, ctype: CType, initializer: object) -> None:
        """Note what an object just declared holds, where that is known.

        `initializer` is None for one that may change, or was given nothing.
        """

        value: "int | None" = None
        if initializer is not None and isinstance(ctype, IntegerType) and isinstance(
            initializer, Node
        ):
            try:
                value = _wrap(
                    ConstantEvaluator(self.filename, self.constants_here()).value(
                        initializer
                    ),
                    ctype.size,
                    ctype.signed,
                )
            except CCompileError:
                value = None
        if value is not None or len(self.settled) > 1:
            self.settled[-1][name] = value

    def constants_here(self) -> "_ConstantsInScope":
        return _ConstantsInScope(self.settled, self.enumerators)

    def at_function_declarator(self) -> bool:
        """Whether what follows is ``*``... ``name`` ``(`` -- a function, not an
        object. ``int (*p)(void)`` fails this test at its very first token."""

        index = self.plain_name_index()
        if index is None or index + 1 >= len(self.tokens):
            return False
        return self.tokens[index + 1].value == "("

    def plain_name_index(self) -> int | None:
        """The index of the name in a plain ``*``... ``name`` declarator, or
        ``None`` where the declarator opens with something else - the ``(`` of
        ``int (*p)(void)`` or of ``int (*f(int))(int)``."""

        index = self.index
        while index < len(self.tokens):
            token = self.tokens[index]
            if token.value == "*" or (
                token.kind == "identifier"
                and (
                    token.value in _QUALIFIERS
                    or token.value in _IGNORED_SPECIFIERS
                )
            ):
                index += 1
                continue
            break
        if index >= len(self.tokens):
            return None
        name = self.tokens[index]
        if name.kind != "identifier" or name.value in _RESERVED:
            return None
        return index

    def object_declaration(self, base: CType, fixed: bool = False) -> None:
        """``TYPE name[= init], *other, third[3];`` at file scope."""

        while True:
            ctype, name = self.declarator(base)
            name_token = self.declared_token
            if not name:
                self.error("a file-scope declaration needs a name", name_token)
            if isinstance(ctype, FunctionType):
                self.function_declared(ctype, name_token)
                return
            initializer: object = None
            if self.accept("="):
                initializer = self.initializer()
            self.declare_global(
                GlobalObject(
                    name, ctype, initializer, name_token,
                    max(self.requested_alignment, self.alignments_marked.pop(name, 0)),
                )
            )
            self.settle(name, ctype, initializer if fixed else None)
            if self.accept(";"):
                return
            self.take(",")

    def declare_global(self, entry: GlobalObject) -> None:
        if entry.name in self.functions or entry.name in self.externs:
            self.error(
                f"{entry.name!r} is already declared as a function", entry.token
            )
        if entry.name in self.enumerators:
            self.error(
                f"{entry.name!r} is already an enumeration constant", entry.token
            )
        previous = self.globals.get(entry.name)
        if previous is not None:
            # C's tentative definitions: `int x; int x = 1;` is one object. Two
            # initializers for it are not, and neither is a change of type.
            if previous.ctype != entry.ctype:
                self.error(
                    f"{entry.name!r} was declared {previous.ctype} and is now "
                    f"declared {entry.ctype}",
                    entry.token,
                )
            if previous.initializer is not None and entry.initializer is not None:
                self.error(f"{entry.name!r} is initialized twice", entry.token)
            if entry.initializer is None:
                return
        self.globals[entry.name] = entry

    def function_definition(
        self, result: CType, name_token: Token, convention: "str | None" = None
    ) -> None:
        name = str(name_token.value)
        self.take("(")
        parameters: list[tuple[CType, str]] = []
        variadic = False
        if self.at(")") and self.peek().value == ";":
            # `int f();` - a declaration that says nothing about parameters,
            # which is how C before prototypes declared everything and how
            # some headers still do. What it takes is whatever the
            # declaration or definition that follows says; until one does,
            # it takes none, and a call handing it something is refused.
            if name not in self.functions:
                self.unprototyped.add(name)
        if not self.accept(")"):
            if self.at("void") and self.peek().value == ")":
                self.take("void")
                self.take(")")
            else:
                while True:
                    if self.at("..."):
                        # `int f(int n, ...)`. The extra arguments are promoted
                        # and written into a run of cells at the call, and the
                        # address of that run is the `va_list`.
                        self.take("...")
                        if not parameters:
                            self.error(
                                "a variadic function needs a named parameter "
                                "before the '...', because `va_start` names it"
                            )
                        variadic = True
                        self.take(")")
                        break
                    self.parameters_being_read += 1
                    try:
                        parameter_type, parameter_name = self.declarator(
                            self.type_specifier(), optional=True
                        )
                    finally:
                        self.parameters_being_read -= 1
                    if isinstance(parameter_type, ArrayType):
                        # A parameter of array type is adjusted to a pointer,
                        # and one of function type to a pointer to the
                        # function (C11 6.7.6.3p7-8) - the same adjustment
                        # `parameter_list` makes, so that `int apply(int
                        # f(int), int x)` agrees with `int (*f)(int)` in the
                        # prototype and calls f(x) as a pointer does.
                        parameter_type = PointerType(parameter_type.element)
                    elif isinstance(parameter_type, FunctionType):
                        parameter_type = PointerType(parameter_type)
                    parameters.append((parameter_type, parameter_name))
                    if self.accept(")"):
                        break
                    self.take(",")
        self.register_function(name_token, result, parameters, variadic, convention)

    def function_declared(self, ctype: FunctionType, name_token: Token) -> None:
        """A function whose declarator ``declarator`` read whole.

        ``int (*BIO_meth_get_write(const BIO_METHOD *biom))(BIO *, const char
        *, int);`` declares a function of ``biom`` that returns a pointer to a
        function - the shape every OpenSSL accessor of a method table has,
        and one ``TYPE *... name(params)`` cannot spell without a typedef.
        The declarator grammar builds the right type for it; what it does
        not keep is the parameter names, and ``declared_parameters`` carries
        those alongside. From here it is the function any prototype or
        definition is: the same redeclaration check, the same body.
        """

        name = str(name_token.value)
        if self.at(","):
            self.error(
                f"{name!r} is declared as a function in a declaration that goes "
                f"on to declare something else; declare each function in its "
                f"own declaration",
                self.token,
            )
        parameters = self.declared_parameters
        if parameters is None:
            # `typedef int T(int); T f;` - the function type came whole from
            # the typedef, which names no parameter. A prototype needs none;
            # a definition does, and C says as much (6.9.1p2: a definition's
            # function type is not inherited from a typedef).
            if self.at("{"):
                self.error(
                    f"{name!r} is defined with a function type taken from a "
                    f"typedef; a definition has to spell its own parameters, "
                    f"so write '{ctype.result} {name}(...)' with each "
                    f"parameter named",
                    self.token,
                )
            parameters = tuple((held, "") for held in ctype.parameters)
        self.register_function(name_token, ctype.result, list(parameters), False)

    def register_function(
        self,
        name_token: Token,
        result: CType,
        parameters: list[tuple[CType, str]],
        variadic: bool,
        convention: "str | None" = None,
    ) -> None:
        """Record a prototype, or parse and record a definition, once its
        result type and named parameters are known and the parser stands at
        the ``;`` or ``{`` that follows the declarator."""

        name = str(name_token.value)
        if name in self.externs and name in _CABI_SYMBOLS and self.at(";"):
            # The same function declared twice, which C allows outright. The
            # first was py2bin's own header binding the name to the ABI it
            # emits a call for; the second is a platform set declaring its own
            # entry point, and a program that includes <fileapi.h> after
            # <windows.h> gets exactly that. It is checked against the same
            # table the first was, so a header that disagrees about what the
            # function takes is still refused - by the disagreement, and not
            # by having been written down twice.
            self.check_vetted_abi(
                name, result, [held for held, _spelled in parameters], name_token
            )
            self.take(";")
            return
        if name in self.externs or name in self.globals:
            self.error(f"{name!r} is already declared", name_token)
        previous = self.functions.get(name)
        if (
            previous is not None
            and previous.token.origin.startswith("<")
            and not name_token.origin.startswith("<")
            and not name.startswith("__py2bin")
            and (
                not self.at(";")
                or previous.result != result
                or len(previous.parameters) != len(parameters)
                or not all(
                    _agree(old, new)
                    for (old, _), (new, _) in zip(previous.parameters, parameters)
                )
            )
        ):
            # One of the functions py2bin's own headers carry, and the program
            # has its own of that name. It is the program's: elsewhere the
            # library's is only linked where nobody wrote one.
            previous = None
        if (
            previous is not None
            and name in self.unprototyped
            and previous.body is None
            and (parameters or variadic)
        ):
            # The first declaration to say what it takes. Nothing has called
            # it with arguments yet - that would have been refused - so the
            # parameters are simply these.
            self.unprototyped.discard(name)
            if previous.result != result:
                self.check_redeclaration(previous, result, [], name_token)
            previous.parameters = parameters
            previous.variadic = variadic
        if previous is not None:
            self.check_redeclaration(previous, result, parameters, name_token)
            # Named on any one declaration, it is the function's: a prototype
            # written `__stdcall` and a definition that leaves the word off are
            # still one function, and one Windows may call.
            convention = convention or previous.convention
        if self.accept(";"):
            # A prototype. It carries no body, and repeating it is legal C as
            # long as the signature agrees, which check_redeclaration enforced.
            if previous is None:
                self.functions[name] = Function(
                    name, result, parameters, None, name_token, variadic, convention
                )
            else:
                previous.convention = convention
            return
        if previous is not None and previous.body is not None:
            self.error(f"{name!r} is already defined", name_token)
        # A parameter with no name is one the body does not use, which C++
        # has always allowed and C allows as of C23 - and which a generated
        # callback is full of: an event handler takes the object it fired on
        # and usually wants only the arguments. Given a name nothing can
        # spell, so it takes its place in the frame and nothing reaches it.
        parameters = [
            (held, spelled or f"{_UNNAMED_PARAMETER}{index}")
            for index, (held, spelled) in enumerate(parameters)
        ]
        seen: set[str] = set()
        for parameter_type, parameter_name in parameters:
            if parameter_name in seen:
                self.error(f"duplicate parameter {parameter_name!r}", name_token)
            seen.add(parameter_name)
            if isinstance(parameter_type, VoidType):
                self.error("a parameter cannot have type void", name_token)
        # The signature is registered before the body is parsed so that the
        # function's own name -- and any name a prototype introduced -- resolves
        # inside it. That is what makes direct and mutual recursion parseable.
        self.functions[name] = Function(
            name, result, parameters, None, name_token, variadic, convention
        )
        # A parameter takes its name from its type too, and for the whole
        # body: `void write(struct path path)` is as ordinary as the local.
        self.shadowing.append({spelled for _held, spelled in parameters})
        self.settled.append({spelled: None for _held, spelled in parameters})
        try:
            body = self.compound_statement()
        finally:
            self.shadowing.pop()
            self.settled.pop()
        self.functions[name] = Function(
            name, result, parameters, body, name_token, variadic, convention
        )

    def check_redeclaration(
        self,
        previous: Function,
        result: CType,
        parameters: list[tuple[CType, str]],
        name_token: Token,
    ) -> None:
        """C requires a redeclaration to agree with what came before."""

        if previous.result != result:
            self.error(
                f"{previous.name!r} was declared to return {previous.result} and is "
                f"now declared to return {result}",
                name_token,
            )
        if len(previous.parameters) != len(parameters):
            self.error(
                f"{previous.name!r} was declared with {len(previous.parameters)} "
                f"parameter(s) and is now declared with {len(parameters)}",
                name_token,
            )
        for position, ((old, _old_name), (new, _new_name)) in enumerate(
            zip(previous.parameters, parameters), 1
        ):
            if not _agree(old, new):
                self.error(
                    f"parameter {position} of {previous.name!r} was declared "
                    f"{old} and is now declared {new}",
                    name_token,
                )

    def extern_prototype(self) -> None:
        """``extern TYPE name(TYPE, ...);`` -- a declaration, and only that.

        Where the name is one py2bin's adapter ABI vets, the prototype is
        bound to that ABI here: writing it out is what removes the need for a
        preprocessor, since the source states the exact ABI it uses and the
        compiler checks that statement against the table it will actually
        emit a call for.

        Every other prototype is an ordinary forward declaration and is read
        as one. Whether the symbol exists is not a question this line can
        answer, and it used to be answered here anyway, out of the vetted
        table: `extern int helper(int);` was refused outright because
        'helper' was not a name py2bin had heard of, even with the definition
        of `helper` thirty lines further down the same file. The question is
        settled later by whoever can settle it -- the definition in this
        unit, the library `--library` named, or the diagnostic at a call that
        finds neither.
        """

        base = self.type_specifier()
        if self.plain_name_index() is None:
            # `extern int (*EVP_MD_meth_get_init(const EVP_MD *md))(EVP_MD_CTX
            # *ctx);` - a function returning a pointer to a function, which
            # is how OpenSSL spells every accessor of a method table and how
            # its deprecation macro, standing in for the storage class, hands
            # it here. Or `extern int (*handler)(int);`, an object. Neither
            # begins with a name, so the whole declarator is read and the
            # type it built says which of the two this is.
            ctype, name = self.declarator(base)
            name_token = self.declared_token
            if not name:
                self.error("an extern declaration needs a name", name_token)
            if isinstance(ctype, FunctionType):
                self.function_declared(ctype, name_token)
                return
            self.extern_object(base, ctype, name)
            return
        result = self.pointer_suffix(base)
        name_token = self.identifier()
        name = str(name_token.value)
        if not self.at("("):
            self.extern_object(base, self.declarator_suffix(result), name)
            return
        if name not in _CABI_SYMBOLS:
            # `extern` adds nothing to a function declaration that C does not
            # already give it, so hand the rest to the path a prototype
            # written without the keyword takes. That path knows about a
            # repeated declaration, about a definition following it, and about
            # a body arriving right here, which `extern int f(void) { ... }`
            # is entitled to have.
            self.function_definition(result, name_token)
            return
        self.take("(")
        declared: list[CType] = []
        if not self.accept(")"):
            while True:
                parameter_type = self.pointer_suffix(self.type_specifier())
                if isinstance(parameter_type, VoidType) and not declared:
                    pass
                else:
                    declared.append(parameter_type)
                if self.token.kind == "identifier" and not self.at_type():
                    self.identifier()
                if self.accept(")"):
                    break
                self.take(",")
        self.take(";")
        if name not in _CABI_SYMBOLS:
            self.error(
                f"external symbol {name!r} is not in py2bin's vetted adapter ABI; "
                f"choose one of {', '.join(sorted(_CABI_SYMBOLS))}",
                name_token,
            )
        self.check_vetted_abi(name, result, declared, name_token)
        if name in self.functions:
            self.error(f"{name!r} is already declared", name_token)
        if name in self.externs:
            # Declared twice, which C allows outright, and the path a
            # prototype without the `extern` keyword takes has always allowed
            # it here. py2bin's own <chrono> binds `QueryPerformanceCounter`
            # to the ABI it emits a call for, and <windows.h> declares the
            # same entry point; a program that includes both got exactly
            # this. Both have just been checked against the same table, so a
            # header that disagrees about what the function takes is still
            # refused - by the disagreement, and not by having been written
            # down twice.
            return
        self.externs[name] = result
        self.extern_parameters[name] = tuple(declared)

    def extern_object(self, base: CType, ctype: CType, name: str) -> None:
        """``extern GUID IID_IThing;`` -- an object defined somewhere else.

        py2bin compiles one translation unit and has no linker, so nothing
        can ever give this name a value. That used to be said here, at the
        declaration, and here is the wrong place for it: a generated COM
        header ends every interface it declares with a pair of RPC
        interface-spec handles that a program calling that interface in its
        own process never names, so 55 of the 1350 headers in one published
        set stopped on a line whose only effect on them was to be read.

        So the name is written down and nothing is reserved for it, and the
        refusal happens where the program actually reads it -- see
        ``Lowerer.defined_nowhere``. Nothing is quietly given a value: a name
        with no storage cannot be loaded from by accident.
        """

        self.declared_elsewhere.setdefault(name, ctype)
        if self.at("="):
            # `extern int x = 5;` is a definition, whatever the keyword says,
            # and this path reserves no storage for anything. Left to fall
            # through it stopped on a bare "expected ';'", which pointed at
            # the wrong thing; the sentence the declaration used to get is
            # the right one.
            self.error(
                f"'extern {name}' with an initializer is a definition; py2bin "
                f"reserves no storage for a name declared 'extern', so drop "
                f"the 'extern' to define the object here",
                self.token,
            )
        while self.accept(","):
            more, spelled = self.declarator(base)
            if spelled:
                self.declared_elsewhere.setdefault(spelled, more)
        self.take(";")

    def check_vetted_abi(
        self,
        name: str,
        result: CType,
        declared: "list[CType]",
        name_token: Token,
    ) -> None:
        """Check a prototype against the ABI py2bin will actually emit a call for.

        The source states the exact ABI it uses and this compares that
        statement with the table, which is what removes the need to trust a
        header.
        """

        _symbol, signature = _CABI_SYMBOLS[name]
        if len(declared) != len(signature):
            self.error(
                f"prototype for {name!r} declares {len(declared)} parameter(s) but "
                f"its vetted adapter ABI takes {len(signature)}",
                name_token,
            )
        for position, (declared_type, kind) in enumerate(zip(declared, signature), 1):
            if not _matches_abi(declared_type, kind):
                self.error(
                    f"parameter {position} of {name!r} is declared "
                    f"{declared_type!r} but its vetted adapter ABI passes {kind!r}",
                    name_token,
                )
        if not _matches_abi(result, _CABI_RESULTS[name], result=True):
            self.error(
                f"prototype for {name!r} returns {str(result)!r} but its vetted "
                f"adapter ABI returns {_CABI_RESULTS[name]!r}",
                name_token,
            )


def _abi_kind(held: CType, result: bool = False) -> "str | None":
    """How a value of this type travels: a pointer, a word, or a double.

    None where py2bin cannot pass it at all - a struct by value, which no
    part of this compiler does - so the caller leaves the function alone and
    the ordinary diagnostic reports it.
    """

    if isinstance(held, VoidType):
        return "void" if result else None
    if isinstance(held, (PointerType, ArrayType)):
        return "ptr"
    if isinstance(held, FloatingType):
        # A double travels in the floating register file, and "f64" is the
        # name the call emitters know that shape by - spelled "double" here,
        # the kind matched nothing they test for, and an integer argument to
        # a double parameter went out in x0 while the callee read d0. A
        # `float` is the same register at half the width, and no call here
        # converts to or from single precision: None, and bind_libraries
        # says so by name where the function is called.
        # A `long double` is not that register on every platform - x86-64
        # outside Windows passes one in memory, sixteen bytes of it - so it
        # crosses to no platform function at all.
        return "f64" if held.size == 8 and held != LONG_DOUBLE else None
    if isinstance(held, IntegerType):
        return "int"
    return None


def _literal_type(token: Token, filename: str, target: str = "") -> CType:
    """The type C gives an integer constant: C11 6.4.4.1 table.

    The first type in the list that can represent the value wins. A ``u``
    suffix keeps the list unsigned; an ``l``/``ll`` suffix drops the narrower
    entries; and only a hexadecimal or octal constant may pick an unsigned type
    it was not asked for, which is what gives ``0xFFFFFFFFFFFFFFFF`` the value
    18446744073709551615 rather than -1.
    """

    suffix = token.suffix
    value = int(token.value)
    longs = min(suffix.count("l"), 2)
    # `long` is as wide as the target says, so which type a constant lands in
    # is the target's answer too: on Windows a value past 32 bits written
    # with one `l` is a `long long`, because a `long` there cannot hold it.
    long_type = long_for(target)
    ulong_type = ulong_for(target)
    if "u" in suffix:
        candidates = [UINT, ulong_type, ULLONG][longs:]
    elif token.radix == 10:
        candidates = [INT, long_type, LLONG][longs:]
    else:
        candidates = [INT, UINT, long_type, ulong_type, LLONG, ULLONG][longs * 2 :]
    for candidate in candidates:
        bits = candidate.size * 8
        low = 0 if not candidate.signed else -(1 << (bits - 1))
        high = (1 << bits) - 1 if not candidate.signed else (1 << (bits - 1)) - 1
        if low <= value <= high:
            return candidate
    raise CCompileError(
        filename,
        token.line,
        token.column,
        f"the integer constant {value} does not fit any C integer type; a "
        "decimal constant never becomes unsigned on its own, so write the 'u' "
        "suffix if that is what you meant",
    )


def _matches_abi(ctype: CType, kind: str, *, result: bool = False) -> bool:
    if kind == "void":
        return isinstance(ctype, VoidType)
    if kind == "int":
        return isinstance(ctype, IntegerType)
    if kind == "ptr":
        return isinstance(ctype, PointerType)
    if kind == "handle":
        # A whole machine word the callee never dereferences: a pointer, or
        # an integer as wide as one. `SOCKET` is `UINT_PTR` - `unsigned long
        # long` on every target py2bin builds for - so a prototype written
        # the way Windows writes it was being refused for agreeing with
        # Windows. A narrower integer stays refused, because there the
        # difference is real: half the word would be left behind.
        return isinstance(ctype, PointerType) or (
            isinstance(ctype, IntegerType)
            and ctype.size == size_of(PointerType(VOID))
        )
    if kind == "f64":
        # Specifically a double. A C ``float`` is passed in the same register
        # class but is half the width, so accepting it would hand the callee
        # a value it reads as twice the bits it was given.
        return isinstance(ctype, FloatingType) and ctype.size == 8
    if kind in {"cstr", "cfmt", "cdata"}:
        return not result and isinstance(ctype, PointerType) and ctype.target in {
            CHAR,
            SCHAR,
            UCHAR,
        }
    return False


# --- compile-time constant evaluation ----------------------------------------


class _ConstantsInScope:
    """What a name stands for in a constant expression, nearest scope first."""

    def __init__(
        self, layers: "list[dict[str, int | None]]", enumerators: "dict[str, int]"
    ) -> None:
        self.layers = layers
        self.enumerators = enumerators

    def __contains__(self, name: str) -> bool:
        for layer in reversed(self.layers):
            if name in layer:
                return layer[name] is not None
        return name in self.enumerators

    def __getitem__(self, name: str) -> int:
        for layer in reversed(self.layers):
            if name in layer:
                return layer[name]
        return self.enumerators[name]


#: What the C++ translation calls the part of a class that is its base, and
#: the pointer to one that is shared.
_A_BASE_PART = re.compile(r"__base\d*|__vbase_\w+")


def _way_through_a_base(
    owner: StructType, name: str
) -> "list[tuple[str, bool]] | None":
    """The bases to go through to reach a member C++ inherits.

    Each as the member that holds it and whether that is a pointer. The
    nearest one that has the name, which is the one C++ means: `rows[1].v`
    where `v` belongs to what `rows` is an array of the kids of.
    """

    waiting: "list[tuple[StructType, list[tuple[str, bool]]]]" = [(owner, [])]
    while waiting:
        held, way = waiting.pop(0)
        for part in held.members or ():
            if not _A_BASE_PART.fullmatch(part.name or ""):
                continue
            pointed = isinstance(part.ctype, PointerType)
            base = part.ctype.target if pointed else part.ctype
            if not isinstance(base, StructType):
                continue
            longer = [*way, (part.name, pointed)]
            if base.member(name) is not None:
                return longer
            waiting.append((base, longer))
    return None


def _a_standard_stream(node: Node) -> bool:
    """Whether an argument is `stdout` or `stderr`, spelled as itself."""

    return (
        isinstance(node, Unary)
        and node.operator == "&"
        and isinstance(node.operand, Identifier)
        and node.operand.name in ("__py2bin_stdout_file", "__py2bin_stderr_file")
    )


class ConstantEvaluator:
    """Evaluates the constant expressions C needs before code generation.

    Array lengths and ``case`` labels must be known at compile time, and they
    are parsed before any lowering context exists, so this is a small standalone
    interpreter over the syntax tree rather than a pass over the IR.
    """

    def __init__(
        self, filename: str, names: "dict[str, int] | _ConstantsInScope | None" = None
    ):
        self.filename = filename
        #: The enumeration constants in scope. C makes each one an integer
        #: constant expression, so it may stand in an array length, a `case`
        #: label, or the value of a later enumerator - which is how every
        #: enum a COM header generates is written: each entry is the one
        #: before it plus one.
        self.names = names if names is not None else {}

    def error(self, message: str, token: Token):
        raise CCompileError(
            token.origin or self.filename, token.line, token.column, message
        )

    def value(self, node: Node) -> int:
        result = self.evaluate(node)
        return result

    def evaluate(self, node: Node) -> int:
        if isinstance(node, IntLiteral):
            return node.value
        if isinstance(node, Identifier):
            if node.name in self.names:
                return self.names[node.name]
            self.error(
                f"{node.name!r} is not a constant; only an enumeration "
                "constant may stand in a constant expression",
                node.token,
            )
        if isinstance(node, FloatLiteral):
            self.error(
                "a floating constant is not an integer constant expression; an "
                "array length and a 'case' label must be integers",
                node.token,
            )
        if isinstance(node, AlignofType):
            return align_of(node.ctype)
        if isinstance(node, SizeofType):
            size = size_of(node.ctype)
            if size is None:
                self.error(f"sizeof({node.ctype}) needs a complete type", node.token)
            return size
        if isinstance(node, Unary):
            operand = self.evaluate(node.operand)
            if node.operator == "+":
                return operand
            if node.operator == "-":
                return -operand
            if node.operator == "~":
                return ~operand
            if node.operator == "!":
                return int(operand == 0)
            self.error(
                f"unary {node.operator!r} is not allowed in a constant expression",
                node.token,
            )
        if isinstance(node, Cast):
            value = self.evaluate(node.operand)
            if not isinstance(node.ctype, IntegerType):
                self.error(
                    "only integer casts are allowed in a constant expression",
                    node.token,
                )
            return _wrap(value, node.ctype.size, node.ctype.signed)
        if isinstance(node, Conditional):
            return (
                self.evaluate(node.body)
                if self.evaluate(node.test)
                else self.evaluate(node.alternative)
            )
        if isinstance(node, Logical):
            left = self.evaluate(node.left)
            if node.operator == "&&":
                return int(bool(left) and bool(self.evaluate(node.right)))
            return int(bool(left) or bool(self.evaluate(node.right)))
        if isinstance(node, Binary):
            left = self.evaluate(node.left)
            right = self.evaluate(node.right)
            if node.operator in {"/", "%"} and right == 0:
                self.error("division by zero in a constant expression", node.token)
            operations = {
                "+": lambda a, b: a + b,
                "-": lambda a, b: a - b,
                "*": lambda a, b: a * b,
                "/": lambda a, b: abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1),
                "%": lambda a, b: a - (abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)) * b,
                "&": lambda a, b: a & b,
                "|": lambda a, b: a | b,
                "^": lambda a, b: a ^ b,
                "<<": lambda a, b: a << b,
                ">>": lambda a, b: a >> b,
                "<": lambda a, b: int(a < b),
                "<=": lambda a, b: int(a <= b),
                ">": lambda a, b: int(a > b),
                ">=": lambda a, b: int(a >= b),
                "==": lambda a, b: int(a == b),
                "!=": lambda a, b: int(a != b),
            }
            operation = operations.get(node.operator)
            if operation is None:
                self.error(
                    f"{node.operator!r} is not allowed in a constant expression",
                    node.token,
                )
            return operation(left, right)
        self.error(
            "this expression is not a constant expression; an array length and a "
            "'case' label must be known at compile time",
            node.token,
        )


def _wrap(value: int, size: int, signed: bool) -> int:
    modulus = 1 << (size * 8)
    value &= modulus - 1
    if signed and value >= modulus >> 1:
        value -= modulus
    return value


def _s64(value: int) -> int:
    return _wrap(value, 8, True)


def _u64(value: int) -> int:
    return value & 0xFFFFFFFFFFFFFFFF


# --- IR construction helpers -------------------------------------------------


def _fold(operator: str, left: int, right: int) -> int | None:
    """Constant-fold one IR operation with exact 64-bit wrapping semantics."""

    if operator == "add":
        return _s64(left + right)
    if operator == "sub":
        return _s64(left - right)
    if operator == "mul":
        return _s64(left * right)
    if operator == "and":
        return _s64(_u64(left) & _u64(right))
    if operator == "or":
        return _s64(_u64(left) | _u64(right))
    if operator == "xor":
        return _s64(_u64(left) ^ _u64(right))
    if operator == "lshift":
        return _s64(_u64(left) << (right & 63))
    if operator == "rshift":
        return _s64(left >> (right & 63))
    if operator == "urshift":
        return _s64(_u64(left) >> (right & 63))
    if right == 0:
        return None  # division by zero is undefined; let it happen at runtime
    if operator == "sdiv":
        quotient = abs(left) // abs(right)
        return _s64(quotient if (left < 0) == (right < 0) else -quotient)
    if operator == "smod":
        remainder = abs(left) % abs(right)
        return _s64(remainder if left >= 0 else -remainder)
    if operator == "udiv":
        return _s64(_u64(left) // _u64(right))
    if operator == "umod":
        return _s64(_u64(left) % _u64(right))
    return None


_COMPARISONS = {
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "lt": lambda a, b: a < b,
    "le": lambda a, b: a <= b,
    "gt": lambda a, b: a > b,
    "ge": lambda a, b: a >= b,
    "ult": lambda a, b: _u64(a) < _u64(b),
    "ule": lambda a, b: _u64(a) <= _u64(b),
    "ugt": lambda a, b: _u64(a) > _u64(b),
    "uge": lambda a, b: _u64(a) >= _u64(b),
}


def _constant(value: int) -> IntConstant:
    """Build an ``IntConstant`` in the IR's one canonical form.

    Every integer in the IR is a 64-bit bit pattern read as SIGNED, because
    that is what the machine registers hold. A constant that arrives as an
    unsigned quantity -- ``0xFFFFFFFFFFFFFFFFull``, or a ``case`` label of an
    unsigned type -- has to be converted here. The encoders mask to 64 bits
    anyway, so skipping this looks harmless; it is not, because the constant
    folder then compares and divides Python integers of arbitrary width, and
    ``(long)0xFFFFFFFFFFFFFFFE >= 79490271399379139`` folds to true when the
    same expression computed at runtime is false.
    """

    return IntConstant(_s64(value))


def _value_of(expression: IntExpression) -> int | None:
    return expression.value if isinstance(expression, IntConstant) else None


def _binary(operator: str, left: IntExpression, right: IntExpression) -> IntExpression:
    a, b = _value_of(left), _value_of(right)
    if a is not None and b is not None:
        folded = _fold(operator, a, b)
        if folded is not None:
            return IntConstant(folded)
    if b == 0 and operator in {"add", "sub", "or", "xor", "lshift", "rshift", "urshift"}:
        return left
    if a == 0 and operator == "add":
        return right
    if b == 1 and operator in {"mul", "sdiv", "udiv"}:
        return left
    if a == 1 and operator == "mul":
        return right
    if (a == 0 or b == 0) and operator == "mul":
        return IntConstant(0)
    return IntBinary(operator, left, right)


def _compare(operator: str, left: IntExpression, right: IntExpression) -> IntExpression:
    a, b = _value_of(left), _value_of(right)
    if a is not None and b is not None:
        return IntConstant(int(_COMPARISONS[operator](a, b)))
    return IntCompare(operator, left, right)


def _is_link_constant(expression: object) -> bool:
    """Whether ``expression`` is a value C may initialize static storage with.

    C11 6.7.9p4: the initializer for an object with static storage duration is
    an arithmetic constant expression, or an address constant -- the address of
    an object or function, optionally offset by a constant. Everything here is
    known before the first instruction runs, which is exactly why start-up can
    place it without evaluating anything.
    """

    if isinstance(
        expression,
        (IntConstant, FloatConstant, CStringConstant, GlobalAddress, FunctionAddress),
    ):
        return True
    if isinstance(expression, IntBinary) and expression.operator in {"add", "sub"}:
        return _is_link_constant(expression.left) and _is_link_constant(
            expression.right
        )
    if isinstance(expression, (FloatBits, BitsFloat)):
        return _is_link_constant(expression.value)
    return False


def _folded_arithmetic(expression: object) -> object:
    """An arithmetic constant expression worked out, where it is one.

    `double g = 3;` and `double h = (double)7 / 2;` are constants by C11
    6.6p8 - an integer constant converted, arithmetic between constants - and
    reached here as a conversion and a division still to be run, so the
    plainest floating initialiser a file can write was refused as not
    constant. Only the conversions and the four operations, on what is
    already a constant; anything else is handed back as it came.
    """

    if isinstance(expression, IntToFloat):
        inner = _folded_arithmetic(expression.value)
        if isinstance(inner, IntConstant):
            value = inner.value
            if not expression.signed:
                value &= (1 << 64) - 1
            return FloatConstant(float(value))
        return expression
    if isinstance(expression, FloatToInt):
        inner = _folded_arithmetic(expression.value)
        if (
            isinstance(inner, FloatConstant)
            and inner.value == inner.value
            and abs(inner.value) < 2.0 ** 63
        ):
            return IntConstant(int(inner.value))
        return expression
    if isinstance(expression, IntBinary):
        # `(int)2.9`: the conversion above, then the shifts or the mask that
        # keep what the type can hold.
        left = _folded_arithmetic(expression.left)
        right = _folded_arithmetic(expression.right)
        if isinstance(left, IntConstant) and isinstance(right, IntConstant):
            value = _fold(expression.operator, left.value, right.value)
            if value is not None:
                return IntConstant(value)
        return expression
    if isinstance(expression, FloatUnary) and expression.operator == "neg":
        inner = _folded_arithmetic(expression.operand)
        if isinstance(inner, FloatConstant):
            return FloatConstant(-inner.value)
        return expression
    if isinstance(expression, FloatBinary) and expression.operator in {
        "add", "sub", "mul", "div",
    }:
        left = _folded_arithmetic(expression.left)
        right = _folded_arithmetic(expression.right)
        if isinstance(left, FloatConstant) and isinstance(right, FloatConstant):
            if expression.operator == "add":
                return FloatConstant(left.value + right.value)
            if expression.operator == "sub":
                return FloatConstant(left.value - right.value)
            if expression.operator == "mul":
                return FloatConstant(left.value * right.value)
            if right.value != 0.0:
                return FloatConstant(left.value / right.value)
        return expression
    if isinstance(expression, BitsFloat):
        # A value rounded to `float` and read back: the same number, at the
        # precision a float holds.
        inner = expression.value
        if isinstance(inner, FloatBits) and inner.size == expression.size == 4:
            held = _folded_arithmetic(inner.value)
            if isinstance(held, FloatConstant):
                import struct

                try:
                    return FloatConstant(
                        struct.unpack("<f", struct.pack("<f", held.value))[0]
                    )
                except OverflowError:
                    return expression
        return expression
    return expression


def _contains_call(value: object) -> bool:
    """True when an IR expression embeds a call, so re-emitting it would repeat it.

    ``Lowerer.extern_call`` and ``Lowerer.direct_call`` pin every call in a slot
    as soon as it is lowered, so nothing this compiler builds should ever trip
    this check. It stays as the guard on the two places that reuse an expression
    -- the address of a read-modify-write target -- because the failure it
    prevents (a call happening twice because its value appeared twice in a tree)
    is the defect this backend has produced most often.
    """

    if isinstance(value, (ExternCall, IRCall, IndirectCall)):
        return True
    if isinstance(value, (tuple, list)):
        return any(_contains_call(item) for item in value)
    for name in getattr(type(value), "__slots__", ()) or ():
        if _contains_call(getattr(value, name)):
            return True
    return False


@dataclasses.dataclass(frozen=True, slots=True)
class Value:
    """A lowered C expression: its type and its canonical IR value.

    Every integer value is kept sign-extended (signed types) or zero-extended
    (unsigned types) into 64 bits, so one representation serves both the
    register file and memory of any width. ``null`` marks the null pointer
    constant, the one integer C lets stand in for a pointer.

    A value whose type is floating carries a ``FloatExpression`` instead, always
    in binary64 -- including one of type ``float``, whose extra precision C11
    6.3.1.8p2 lets an implementation keep until an assignment, cast, argument
    or return removes it. ``ctype`` is what says which of the two ``expr`` is,
    so nothing has to guess.
    """

    ctype: CType
    expr: IntExpression | FloatExpression
    null: bool = False


@dataclasses.dataclass(slots=True)
class Local:
    """A named object and where it lives.

    ``slot`` is a stack-slot index for an automatic object, and a byte offset
    into the module's static storage block when ``static`` is set. The two are
    deliberately different address spaces: a frame dies when its function
    returns, and the static block does not.
    """

    ctype: CType
    slot: int
    static: bool = False
    #: An array whose length varies: the slot holds the address of its room,
    #: which is on the stack below the frame.
    indirect: bool = False
    #: A pointer of the translator's own, to an object it was told may be
    #: taken from. See `Lowerer.taken`.
    taken: bool = False
    #: A parameter taken by value that *is* what the caller handed over, and
    #: so neither copied on the way in nor taken apart on the way out. See
    #: `Lowerer.built_in_place`.
    in_place: bool = False
    #: And one that is handed on by what it was handed as: "m" for an object
    #: to take from, "t" for a temporary, "l" for one that stays as it is.
    #: See `_HANDED_ON`.
    handed_on: str = ""
    #: Declared `const`: returned, it is copied where another would be moved.
    fixed: bool = False


@dataclasses.dataclass(slots=True)
class _VariableSite:
    """One declaration of an array whose length varies, in one function.

    ``saved`` is where the stack pointer was when the declaration last took
    its room, ``count`` how many times it has, and ``marked`` what the
    counts of the declarations around it added up to at that moment.
    """

    scope: object
    saved: int
    count: int
    marked: int


@dataclasses.dataclass(slots=True)
class FunctionContext:
    function: Function
    result_slot: int | None
    return_label: str
    is_main: bool
    #: True while lowering a body that will become a real IR ``Function``, so a
    #: ``return`` becomes a machine return instead of a store-and-jump.
    call_body: bool = False
    labels: dict[str, str] = dataclasses.field(default_factory=dict)
    defined: set[str] = dataclasses.field(default_factory=set)
    pending: list[tuple[str, Token]] = dataclasses.field(default_factory=list)
    #: The arrays of varying length this function declares, in the order
    #: they are written, and where its own first operation is: the slots
    #: those declarations keep their books in are cleared there.
    sites: "list[_VariableSite]" = dataclasses.field(default_factory=list)
    entry: int = 0


@dataclasses.dataclass(slots=True)
class SwitchContext:
    ctype: IntegerType
    cases: list[tuple[int, str]]
    default: str | None
    seen: set[int]


# Every printf conversion py2bin implements, and the C type its argument is
# converted to before it is formatted.
_CONVERSIONS = {
    "d": ("signed", INT),
    "i": ("signed", INT),
    "u": ("unsigned", UINT),
    "x": ("hex", UINT),
    "X": ("HEX", UINT),
    "c": ("char", INT),
    "s": ("string", PointerType(CHAR)),
}
#: printf's floating conversions. py2bin emits the whole formatter itself, so
#: each one is a compile-time choice of shape plus a runtime precision.
_FLOAT_CONVERSIONS = frozenset({"f", "F", "e", "E", "g", "G"})

#: One conversion of a format: flags, width, precision, length, letter.
_A_CONVERSION = re.compile(
    rb"%([-+ #0]*)(\*|\d*)(?:\.(\*|\d*))?(hh|h|ll|l|j|z|t|L|)(.)", re.DOTALL
)


def _read_as_it_runs(literal: "StringLiteral", given: int, answered: bool) -> bool:
    """Whether a literal format is one for the formatter <stdio.h> carries.

    Only where that one does everything the format asks for, and only with an
    argument for each thing it takes: anything else is left to the laid-out
    form, which says what is wrong with it.
    """

    wanted = answered
    taken = 0
    data = literal.data
    at = data.find(b"%")
    while at >= 0:
        found = _A_CONVERSION.match(data, at)
        if found is None:
            return False
        flags, width, precision, length, letter = found.groups()
        at = data.find(b"%", found.end())
        if letter == b"%":
            continue
        if letter not in b"diuxXocspfFeEgGaA" or length == b"L":
            return False
        if length == b"l" and letter in b"sc":
            return False
        taken += 1 + (width == b"*") + (precision == b"*")
        floating = letter in b"fFeEgGaA"
        if floating and precision and precision != b"*" and int(precision) > 120:
            return False
        if (
            letter in b"opaA"
            or b"#" in flags
            or length in (b"j", b"t")
            or (precision is not None and not floating)
            or (width == b"*" and b"0" in flags)
        ):
            if floating and b"#" in flags:
                return False
            wanted = True
    return wanted and taken == given


#: A conversion's precision bounds the output, and the output goes into a fixed
#: frame buffer. 120 leaves room for the 309 integer digits the largest double
#: needs in %f, with the sign and the point, inside _TEXT_BYTES.
_MAXIMUM_PRECISION = 120

#: `%*d` - the width is the argument before the value. Stands for a width in
#: the parsed format where a number would be, so every pass below can tell the
#: two apart by asking rather than by guessing at a sentinel number.
def _negated(width: object) -> IntExpression:
    """The other sign of a width handed over at run time.

    C7.21.6.1p5: a negative width argument means the `-` flag and that width
    without its sign. Both pads are written for a width nobody wrote down,
    and each loop stops at once when its count is not positive - so the sign
    of the number chooses between them without a branch of its own.
    """

    return _binary("sub", IntConstant(0), _width_of(width))


def _width_of(width: object) -> IntExpression:
    """A field width, whether it was written down or handed over."""

    return IntConstant(width) if isinstance(width, int) else width


class _FromAnArgument:
    def __repr__(self) -> str:  # pragma: no cover - a marker, shown in traces
        return "<width from an argument>"


_FROM_AN_ARGUMENT = _FromAnArgument()

#: The widest field printf will pad to. The formatter builds its answer in a
#: fixed frame buffer, and a width past that would write off the end of it.
_MAXIMUM_FIELD = 120

#: The two that format into a buffer rather than onto stdout. Compiled like
#: `printf` is - the format is read here, and the code that writes it out is
#: emitted - so there is no C library underneath these either.
_INTO_A_BUFFER = frozenset(
    {"sprintf", "snprintf", "swprintf", "swprintf_s", "_snwprintf"}
)

#: The ones that write wide characters. Same formatting, wider stores: what
#: a program reaches for when the thing it is talking to takes UTF-16.
_WIDE_BUFFER = frozenset({"swprintf", "swprintf_s", "_snwprintf"})

#: The ones told how much room they have. `sprintf` is not; the rest are,
#: except where C++'s array overload took the room from the array instead.
_BOUNDED_BUFFER = frozenset({"snprintf", "swprintf", "swprintf_s", "_snwprintf"})

#: What `<stdarg.h>` gives a program. Each is compiled rather than called:
#: a `va_list` is a pointer into the cells the call wrote, `va_arg` reads one
#: and steps past it, and `va_end` has nothing to undo.
_VARIADIC_BUILTINS = frozenset({"va_start", "va_arg", "va_end", "va_copy"})

#: The hidden parameter a variadic function is given: where its extra
#: arguments were written. Named so no program can collide with it.
_VARIADIC_PARAMETER = "__py2bin_va_area"

#: The hidden parameter a function answering a struct or a union is given:
#: where the caller wants the answer written. Every parameter travels in one
#: word, and an aggregate does not fit in one - so what travels is its
#: address, and the copy C promises happens at one end or the other.
_RESULT_POINTER = "__py2bin_result_area"


def _reaches_an_answer(node: Node, type_of) -> bool:
    """Whether this names part of a value a call has just answered.

    The object such a member belongs to stops existing at the end of the
    expression, so C makes the whole thing a value and not an lvalue.
    """

    inside: list[Node] = []
    while True:
        if isinstance(node, MemberAccess) and not node.through_pointer:
            node = node.base
        elif isinstance(node, Index):
            # `answers().xs[1]` reaches into the answer the same way `.x`
            # does. Walking only member access let a subscript on top of one
            # past the guard below, so `arr().v[0] = 9` was accepted - which
            # C does not allow, and which writes into a slot released at the
            # end of the expression.
            #
            # Not where what is subscripted is a pointer: `row(1)[2] = 9`
            # writes where the answer points, which is somebody's own storage.
            inside.append(node.base)
            node = node.base
        else:
            break
    if not isinstance(node, Call):
        return False
    return not any(isinstance(type_of(base), PointerType) for base in inside)


def _does_something(node: object) -> bool:
    """Whether working this out may change what something else reads."""

    if isinstance(node, (Call, CallThrough, IncDec, Assignment)):
        return True
    if isinstance(node, (list, tuple)):
        return any(_does_something(one) for one in node)
    if not isinstance(node, Node):
        return False
    return any(
        _does_something(getattr(node, field.name))
        for field in dataclasses.fields(node)
        if field.name != "token"
    )


def _by_value_parameter(name: str) -> str:
    """The hidden pointer standing in for an aggregate parameter.

    The name the program wrote goes to the copy made on entry, because that
    is the object the body may write to; the address it was copied from is
    reachable only under this name, which no program can collide with.
    """

    return f"__py2bin_by_value_{name}"

#: Bytes of frame the floating formatter needs. The digit array holds the EXACT
#: decimal expansion of a double: 767 digits for the smallest subnormal (its
#: mantissa times 5**1074), plus one the final rounding carry can add.
_DIGIT_BYTES = 1024
_TEXT_BYTES = 512

#: Stands in for `wchar_t *` and `wchar_t` in the table below, because how
#: wide one is depends on the target and the table is built once.
_WIDE_STRING = PointerType(VoidType())
_WIDE_CHAR = IntegerType("__py2bin_wchar", 0, True, 0)

_LENGTHS = {
    "": {},
    "hh": {"d": SCHAR, "i": SCHAR, "u": UCHAR, "x": UCHAR, "X": UCHAR},
    "h": {"d": SHORT, "i": SHORT, "u": USHORT, "x": USHORT, "X": USHORT},
    # `%ls` and `%lc` name a wide string and a wide character. The type they
    # want depends on the platform, so it is filled in where the target is
    # known rather than named here.
    "l": {
        "d": LONG, "i": LONG, "u": ULONG, "x": ULONG, "X": ULONG,
        "s": _WIDE_STRING, "c": _WIDE_CHAR,
    },
    "ll": {"d": LLONG, "i": LLONG, "u": ULLONG, "x": ULLONG, "X": ULLONG},
    "z": {"d": LONG, "i": LONG, "u": ULONG, "x": ULONG, "X": ULONG},
    "j": {"d": LLONG, "i": LLONG, "u": ULLONG, "x": ULLONG, "X": ULLONG},
}

#: How many stack slots one translation unit's frame may take. This is the
#: same budget the IR enforces rather than a second, tighter one: two numbers
#: for the same limit meant a program could be rejected here at 32 KB while
#: the backend was prepared to give it 512 KB, and the message named a
#: restriction that was not the real one.
_MAXIMUM_SLOTS = MAXIMUM_STACK_SLOTS

#: Bytes of static storage one translation unit may declare. The block is a
#: single mapping obtained at start-up, so the limit is a sanity bound rather
#: than an architectural one; it is stated because exceeding it must be a
#: compile-time rejection and never a mapping that silently fails at run time.
_MAXIMUM_STATIC_BYTES = 8 << 20

#: py2bin's call ABI passes every argument in a register. AAPCS64 has eight
#: integer parameter registers, and stack argument passing is not implemented,
#: so a longer parameter list is rejected rather than silently truncated.
#: Arguments a target can pass. ARM64 implements the AAPCS64 memory
#: argument area; the x86 encoders stop at their register count.
_MAXIMUM_ARGUMENTS = 8
#: Every target now implements its convention's memory argument area.
_STACK_ARGUMENT_TARGETS = frozenset(
    {
        "darwin-arm64",
        "linux-arm64",
        "windows-arm64",
        "darwin-x86_64",
        "linux-x86_64",
        "windows-x86_64",
    }
)
_ARGUMENT_CEILING = 64


# The C math functions the target implements as a single instruction. No
# library is linked and no libm is bundled: py2bin emits the hardware
# operation, which is why these work with no linker at all. Anything needing a
# software implementation (sin, cos, exp, log, pow) is deliberately absent.
_MATH_BUILTINS = {
    "sqrt": "sqrt",
    "fabs": "abs",
    "floor": "floor",
    "ceil": "ceil",
    "trunc": "trunc",
    "round": "round",
}


class Lowerer:
    """Lowers a parsed translation unit to py2bin's native IR."""

    def __init__(
        self,
        unit: TranslationUnit,
        filename: str,
        target: str,
        cplusplus: bool = False,
    ):
        self.enumerators = dict(getattr(unit, "enumerators", {}) or {})
        self.unit = unit
        self.filename = filename
        self.target = target
        #: Whether this is C the C++ translator wrote. See `bound_reference`.
        self.cplusplus = cplusplus
        #: Set as a function of <math.h> is called for the type it was
        #: chosen for, so that the call is not chosen for again.
        self.width_settled = False
        self.operations: list[Operation] = []
        self.stack_slots = 0
        #: The largest the frame ever was, which is what it must be built to.
        #: `stack_slots` falls back at every statement boundary now, so it is
        #: no longer the answer.
        self.peak_slots = 0
        #: One past the highest slot holding something that outlives its
        #: statement. Reclamation never goes below this.
        self.reserved_slots = 0
        self.scopes: list[dict[str, Local]] = []
        self.counter = 0
        self.break_targets: list[str] = []
        self.continue_targets: list[str] = []
        self.switches: list[SwitchContext] = []
        self.functions: list[FunctionContext] = []
        self.active: list[str] = []
        self.buffer_slot: int | None = None
        #: Where formatted output goes when it is not going to stdout:
        #: (buffer slot, limit slot, count slot) for `snprintf`.
        self.sink: "tuple[int, int, int] | None" = None
        #: How many compound literals have been given an object so far.
        self.unnamed_objects = 0
        #: Bytes per character the sink stores. One for a `char` buffer, two
        #: or four for a `wchar_t` one - the platform decides which.
        self.sink_width = 1
        #: The descriptor formatted output goes to when there is no sink: 1
        #: for printf, and 2 inside an `fprintf(stderr, ...)`.
        self.out_fd = 1
        self.digit_slot: int | None = None
        self.text_slot: int | None = None
        self.float_scratch: dict[str, int] = {}
        # The shared floating formatter of the body being lowered: its entry
        # label, the label its dispatch chain lives at, and every site that
        # jumped into it and must be returned to.
        self.float_entry: str | None = None
        self.float_dispatch: str | None = None
        self.float_returns: list[tuple[int, str]] = []
        # And the writers that put what it built where each conversion goes:
        # one per destination, each with its entry, dispatch and sites.
        self.float_writers: "dict[tuple[str, int], tuple[str, str, list[tuple[int, str]]]]" = {}
        # Real calls: every function reached from main, lowered once into its
        # own IR body, plus the set currently being lowered so a call that
        # arrives while its own body is still open (that is, recursion) emits a
        # call rather than trying to lower the body a second time.
        self.calls_are_real = target in CALL_CAPABLE_TARGETS
        self.lowered: dict[str, IRFunction] = {}
        self.lowering: set[str] = set()
        #: Functions in the form that takes a temporary as its parameter.
        self.placed: "dict[str, Function]" = {}
        for name in unit.wholly_placed:
            function = unit.functions.get(name)
            if function is None:
                continue
            places = [
                str(place)
                for place, (ctype, spelled) in enumerate(function.parameters)
                if spelled.startswith(_HANDED_BY_VALUE)
                and isinstance(ctype, PointerType)
                and isinstance(ctype.target, StructType)
                and ctype.target.name in unit.owning
            ]
            unit.functions[name + _ALL_IN_PLACE] = (
                dataclasses.replace(
                    function, name=f"{name}{_IN_PLACE}{'_'.join(places)}"
                )
                if places and function.body is not None
                else function
            )
        #: The functions a `setjmp` is in, which keep nothing in a register.
        self.sets_a_jump: set[str] = set()
        #: Whether the program calls `atexit`; None until it is asked.
        self.at_exit: "bool | None" = None
        #: id(type) -> (the type, the slot its length is kept in), for each
        #: array type whose length was worked out at its declaration.
        self.lengths: "dict[int, tuple[CType, int]]" = {}
        # File-scope objects. They live in the module's static storage block
        # rather than any frame, which is what lets one object be the same
        # object in the entry point and in every function body.
        self.statics: dict[str, Local] = {}
        #: `static int n;` inside a block, by the declaration that wrote it.
        #: Keyed that way so a body inlined into several call sites still
        #: names one object, which is what C says a static local is.
        self.stored_locals: "dict[tuple[int, str], Local]" = {}
        #: The bitfield the last `lvalue` answered about, if it was one. A
        #: bitfield has no address, so the caller gets its unit's and this.
        self.packed: "Member | None" = None
        self.static_bytes = 0

    # --- bookkeeping ---

    def error(self, message: str, token: Token):
        raise CCompileError(
            token.origin or self.filename, token.line, token.column, message
        )

    def emit(self, operation: Operation) -> None:
        self.operations.append(operation)

    def take(self, size: int) -> int:
        """Slots for something whose lifetime ends with the statement.

        The frame is one fixed allocation, so what matters for its size is the
        high-water mark rather than what is outstanding now - :attr:`peak_slots`
        carries that, and is what the emitted frame is built from. Reading the
        live count instead would hand the function a frame smaller than the
        offsets written into its own code.
        """

        slots = max(1, (size + 7) // 8)
        base = self.stack_slots
        self.stack_slots += slots
        if self.stack_slots > _MAXIMUM_SLOTS:
            raise CCompileError(
                self.filename,
                1,
                1,
                f"this function needs more than {_MAXIMUM_SLOTS * 8} bytes of "
                "stack frame; py2bin's native frames are a single fixed "
                "allocation, so split it into smaller functions",
            )
        self.peak_slots = max(self.peak_slots, self.stack_slots)
        return base

    def allocate(self, size: int) -> int:
        """Slots for something that outlives the statement that made it.

        A local, or one of the function-wide scratch areas. Reclaiming these
        at a statement boundary would hand the next statement a slot something
        still holds - which is why the two allocators are separate rather than
        one with a flag nobody remembers to pass.
        """

        base = self.take(size)
        self.reserved_slots = self.stack_slots
        return base

    def new_temp(self) -> int:
        return self.take(8)

    def release_temporaries(self, mark: int) -> None:
        """Give back every temporary slot taken since `mark`.

        Never below :attr:`reserved_slots`: a statement that declared a local
        or first touched the float formatter's scratch raised that floor, and
        those slots are still live even though the statement has finished.
        """

        self.stack_slots = max(mark, self.reserved_slots)

    def new_label(self, prefix: str) -> str:
        self.counter += 1
        return f"c_{prefix}_{self.counter}"

    def declare(self, name: str, ctype: CType, token: Token) -> Local:
        scope = self.scopes[-1]
        if name in scope:
            self.error(f"{name!r} is already declared in this scope", token)
        if isinstance(ctype, FunctionType):
            self.error(
                f"{name!r} is declared as a function inside a block; py2bin "
                "accepts a function declaration only at file scope. Write "
                f"'{ctype.result} (*{name})(...)' for a pointer to a function",
                token,
            )
        size = size_of(ctype)
        if size is None:
            self.error(
                f"cannot declare {name!r} with the incomplete type {ctype}", token
            )
        local = Local(ctype, self.allocate(size))
        scope[name] = local
        return local

    def lookup(self, name: str) -> Local | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        # File scope is the outermost scope, so a local of the same name wins.
        return self.statics.get(name)

    def allocate_static(self, ctype: CType, token: Token, aligned: int = 0) -> int:
        """Reserve aligned space for one file-scope object and return its offset."""

        size = size_of(ctype)
        if size is None:
            self.error(
                f"a file-scope object cannot have the incomplete type {ctype}", token
            )
        alignment = max(align_of(ctype), aligned)
        offset = (self.static_bytes + alignment - 1) & ~(alignment - 1)
        self.static_bytes = offset + size
        if self.static_bytes > _MAXIMUM_STATIC_BYTES:
            self.error(
                f"this translation unit declares more than "
                f"{_MAXIMUM_STATIC_BYTES} bytes of file-scope objects, which is "
                "more static storage than py2bin reserves",
                token,
            )
        return offset

    def address_of(self, local: Local) -> IntExpression:
        """Where an object lives: a frame slot, or the static storage block."""

        if local.static:
            return GlobalAddress(local.slot)
        if local.indirect:
            return IntLoad(local.slot)
        return SlotAddress(local.slot)

    # --- conversions ---

    def fit(self, expression: IntExpression, ctype: CType) -> IntExpression:
        """Reduce ``expression`` to the canonical 64-bit form of ``ctype``."""

        if ctype == BOOL:
            return _compare("ne", expression, IntConstant(0))
        size = size_of(ctype)
        constant = _value_of(expression)
        if size is None or size == 8:
            # Widening to 64 bits is a no-op on the value, but a constant that
            # came in as an unsigned quantity still has to be renormalized so
            # the folder keeps seeing the signed reading of the bit pattern.
            return expression if constant is None else _constant(constant)
        signed = is_signed(ctype)
        if constant is not None:
            return _constant(_wrap(constant, size, signed))
        bits = size * 8
        if signed:
            shift = IntConstant(64 - bits)
            return _binary("rshift", _binary("lshift", expression, shift), shift)
        return _binary("and", expression, IntConstant((1 << bits) - 1))

    # --- floating conversions ---
    #
    # Every floating value in flight is a binary64 double, whatever its C type.
    # These four helpers are the only places that cross between the integer and
    # floating worlds, so the rules live in one place instead of at each use.

    def widen(self, value: Value) -> FloatExpression:
        """The double a floating or integer arithmetic value stands for."""

        if is_floating(value.ctype):
            return value.expr
        assert isinstance(value.ctype, IntegerType)
        # A canonical unsigned value narrower than 64 bits is already a
        # non-negative i64, so only the 64-bit unsigned types need the unsigned
        # conversion -- but they really need it, or 2**64-1 converts to -1.0.
        signed = value.ctype.signed or value.ctype.size < 8
        return IntToFloat(self.fit(value.expr, value.ctype), signed=signed)

    def widened(self, value: Value, common: CType) -> FloatExpression:
        """An operand as the type both are brought to: beside a ``float`` an
        ``int`` is made one, and keeps no more than its digits."""

        if is_floating(value.ctype) or common.size != 4 or value.ctype.size < 4:
            return self.widen(value)
        return self.as_floating(value, common)

    def as_floating(self, value: Value, target: FloatingType) -> FloatExpression:
        """A number as ``target``, rounded once."""

        if target.size == 4 and isinstance(value.ctype, IntegerType) and value.ctype.size == 8:
            # By way of a double, which would round a number of 64 bits first.
            # So what a double has no room for is put into its last place: that
            # there was something there is all the second rounding asks.
            whole = self.materialize(self.fit(value.expr, value.ctype))
            large = _compare(
                "ult", IntConstant(1 << 54),
                _binary("add", whole, IntConstant(1 << 53)),
            ) if value.ctype.signed else _compare(
                "ult", IntConstant(1 << 53), whole
            )
            low = _binary("and", whole, IntConstant(4095))
            marked = _binary("or", _binary("sub", whole, low), _binary(
                "lshift", _compare("ne", low, IntConstant(0)), IntConstant(11)
            ))
            picked = _binary("sub", IntConstant(0), large)
            value = Value(value.ctype, _binary("xor", whole, _binary(
                "and", _binary("xor", whole, marked), picked
            )))
        return self.narrow(self.widen(value), target)

    def narrow(self, expression: FloatExpression, target: FloatingType) -> FloatExpression:
        """Remove the extra precision C requires a conversion to remove."""

        if target.size == 4:
            if isinstance(expression, BitsFloat) and expression.size == 4:
                return expression  # four bytes' worth already
            return BitsFloat(FloatBits(expression, 4), 4)
        return expression

    def to_integer(self, expression: FloatExpression, target: IntegerType) -> IntExpression:
        """C's conversion of a floating value to an integer type: truncate."""

        if target == BOOL:
            return FloatCompare("ne", expression, FloatConstant(0.0))
        # A destination whose range runs past 2**63-1 needs the unsigned
        # instruction; everything narrower fits in a signed 64-bit result and is
        # then reduced by fit() exactly as an integer conversion is.
        signed = target.signed or target.size < 8
        return self.fit(FloatToInt(expression, signed=signed), target)

    def stored_bits(self, expression: object, ctype: CType) -> IntExpression:
        """The integer image an object of ``ctype`` holds in memory.

        A C floating object is its IEEE-754 bit pattern, four bytes wide for a
        ``float`` and eight for a ``double``, so every store goes through the
        same ``HeapStore`` every other C object uses.
        """

        if is_floating(ctype):
            return FloatBits(expression, ctype.size)
        return expression

    def from_bits(self, expression: IntExpression, ctype: CType) -> object:
        """Read back what :meth:`stored_bits` wrote."""

        if is_floating(ctype):
            return BitsFloat(expression, ctype.size)
        return self.fit(expression, ctype)

    def truth(self, value: Value) -> IntExpression:
        """The 0/1 an ``if``, ``while`` or ``&&`` tests a scalar with."""

        if is_floating(value.ctype):
            return FloatCompare("ne", value.expr, FloatConstant(0.0))
        return value.expr

    def assign_convert(
        self, value: Value, target: CType, token: Token, what: str
    ) -> IntExpression | FloatExpression:
        if isinstance(target, FloatingType):
            if is_arithmetic(value.ctype):
                return self.as_floating(value, target)
            if isinstance(value.ctype, PointerType):
                self.error(
                    f"{what} needs {target}, but this is a pointer; C has no "
                    "conversion between a pointer and a floating type at all",
                    token,
                )
            self.error(f"{what} needs {target}, but this is {value.ctype}", token)
        if isinstance(target, IntegerType):
            if isinstance(value.ctype, FloatingType):
                return self.to_integer(value.expr, target)
            if isinstance(value.ctype, IntegerType):
                return self.fit(value.expr, target)
            if isinstance(value.ctype, PointerType) and target == BOOL:
                # C11 6.3.1.2: whether it is a null one.
                return self.fit(value.expr, target)
            if isinstance(value.ctype, PointerType):
                self.error(
                    f"{what} needs {target}, but this is a pointer; C requires an "
                    "explicit cast to convert one to an integer",
                    token,
                )
            self.error(f"{what} needs {target}, but this expression has no value", token)
        if isinstance(target, PointerType):
            if value.null:
                return IntConstant(0)
            if isinstance(value.ctype, PointerType) and compatible(target, value.ctype):
                self.check_convention_kept(value.ctype, target, token, what)
                return value.expr
            if (
                self.cplusplus
                and isinstance(value.ctype, PointerType)
                and isinstance(value.ctype.target, StructType)
                and isinstance(target.target, StructType)
                and _way_to_a_base(value.ctype.target, str(target.target.name)) is not None
            ):
                # A pointer to a class, or a reference to one, handed where
                # its base is wanted: C++ converts it without being asked.
                moved = self.moved_to_a_base(value, target)
                return value.expr if moved is None else moved
            if isinstance(value.ctype, PointerType):
                self.error(
                    f"{what} needs {target}, but this is {value.ctype}; C requires "
                    "an explicit cast between incompatible pointer types",
                    token,
                )
            self.error(f"{what} needs {target}, but this is {value.ctype}", token)
        self.error(f"{what} cannot be given a value of type {value.ctype}", token)

    # --- lvalues and loads ---

    def load(self, ctype: CType, address: IntExpression) -> Value:
        if isinstance(ctype, ArrayType):
            # An array used as a value decays to a pointer to its first element.
            return Value(PointerType(ctype.element), address)
        if isinstance(ctype, FunctionType):
            # A function designator used as a value decays to a pointer to the
            # function (C11 6.3.2.1p4); its "address" already IS that pointer.
            return Value(PointerType(ctype), address)
        if isinstance(ctype, StructType):
            # A struct value is carried as the address of the object. Only
            # assignment, member access and & consume one, and each of those
            # wants the address rather than a word-sized load.
            return Value(ctype, address)
        size = size_of(ctype)
        if size is None:
            raise AssertionError("incomplete lvalue reached the loader")
        if isinstance(ctype, FloatingType):
            # The object's bytes ARE its IEEE bit pattern, so an ordinary
            # integer load reaches it and BitsFloat reinterprets the result.
            return Value(ctype, BitsFloat(HeapLoad(address, size, False), size))
        return Value(ctype, HeapLoad(address, size, is_signed(ctype)))

    def defined_nowhere(self, name: str, token: Token) -> None:
        """Say so where a name declared in another unit is actually read.

        The declaration itself is not the place: a generated COM header ends
        every interface with a pair of RPC interface-spec handles that a
        program calling that interface in its own process never names, and
        refusing them where they are written stopped the header. Refusing
        them here says the same thing at the only point where it matters.
        """

        if name in self.unit.declared_elsewhere:
            self.error(
                f"{name!r} is declared in another translation unit and defined "
                f"in none. py2bin compiles exactly one and has no linker, so "
                f"nothing can give this name a value; define it here, or reach "
                f"what holds it through the library that exports it",
                token,
            )

    def unnamed_object(self, node: CompoundLiteral) -> Identifier:
        """Make the object a compound literal is, and name it for this once.

        A local of the block the literal stands in, declared and filled the
        way `TYPE name = { ... };` would be. The name is new each time this
        is generated: one literal can be generated more than once, where a
        call is written out for each of two paths.
        """

        self.unnamed_objects += 1
        name = f"__py2bin_unnamed_{self.unnamed_objects}"
        self.declaration(
            Declaration(node.token, [(node.ctype, name, node.initializer)])
        )
        return Identifier(node.token, name)

    def lvalue(self, node: Node) -> tuple[CType, IntExpression]:
        if isinstance(node, CompoundLiteral):
            return self.lvalue(self.unnamed_object(node))
        if isinstance(node, Identifier):
            local = self.lookup(node.name)
            if local is None:
                if node.name == "NULL":
                    self.error("the null pointer constant is not an lvalue", node.token)
                if node.name in self.unit.functions:
                    # A function designator. It is not an lvalue in C either,
                    # but '&' and a call both want exactly this pair, and every
                    # other use goes through load(), which decays it.
                    return self.function_designator(node.name, node.token)
                self.defined_nowhere(node.name, node.token)
                self.error(
                    f"{node.name!r} is not a declared local or parameter", node.token
                )
            return local.ctype, self.address_of(local)
        if isinstance(node, Unary) and node.operator == "*":
            pointer = self.rvalue(node.operand)
            if not isinstance(pointer.ctype, PointerType):
                self.error(
                    f"cannot dereference a value of type {pointer.ctype}", node.token
                )
            target = pointer.ctype.target
            if isinstance(target, FunctionType):
                # *fp is the function itself, which decays straight back to the
                # pointer -- which is why (*fp)(x) and fp(x) are the same call,
                # and why **fp is still legal C.
                return target, pointer.expr
            if size_of(target) is None and not varies(target):
                self.error(
                    f"cannot dereference {pointer.ctype}: {target} is an incomplete "
                    "type whose layout py2bin deliberately does not model",
                    node.token,
                )
            return target, pointer.expr
        if isinstance(node, Index):
            return self.lvalue(
                Unary(
                    node.token,
                    "*",
                    Binary(node.token, "+", node.base, node.offset),
                )
            )
        if isinstance(node, MemberAccess):
            # `a.m` needs the address of a, and `p->m` the value of p. Both
            # then add the member's constant offset.
            if node.through_pointer:
                pointer = self.rvalue(node.base)
                if not isinstance(pointer.ctype, PointerType):
                    self.error(
                        f"'->' needs a pointer to a struct or union, not "
                        f"{pointer.ctype}",
                        node.token,
                    )
                owner = pointer.ctype.target
                address = pointer.expr
            else:
                owner, address = self.member_owner(node.base)
            if not isinstance(owner, StructType):
                self.error(
                    f"{'->' if node.through_pointer else '.'} needs a struct or "
                    f"union, not {owner}",
                    node.token,
                )
            if owner.members is None:
                self.error(
                    f"{owner} is incomplete here, so its members are unknown",
                    node.token,
                )
            member = owner.member(node.name)
            if member is None:
                way = _way_through_a_base(owner, node.name)
                if way is not None:
                    reached = node.base
                    through = node.through_pointer
                    for step, pointed in way:
                        reached = MemberAccess(node.token, reached, step, through)
                        through = pointed
                    return self.lvalue(
                        MemberAccess(node.token, reached, node.name, through)
                    )
                self.error(
                    f"{owner} has no member named {node.name!r}", node.token
                )
            # A bitfield is some of the bits of the unit it shares, so what
            # is answered here is that unit's address and the member is left
            # where the caller can find it. Everything that reads or writes
            # one looks; `&` refuses.
            self.packed = member if member.width is not None else None
            if member.offset == 0:
                return member.ctype, address
            return member.ctype, IntBinary(
                "add", address, IntConstant(member.offset)
            )
        self.error("this expression is not an lvalue", node.token)

    def member_owner(self, base: Node) -> "tuple[CType, IntExpression]":
        """Where the object on the left of a `.` lives.

        Usually an lvalue - but C11 6.5.2.3p3 asks only that the operand have
        struct or union type, and `make().x` is how a program reads one field
        out of an answer it does not keep. A call is never an lvalue, so
        reading it as one refused the whole expression; an aggregate value is
        carried as the address of the object here, which is the same address a
        named object would have offered.
        """

        # An assignment is the object assigned to in C++, and its value here
        # is carried the same way: `(a = b).count`.
        if isinstance(base, (Call, Assignment)):
            value = self.rvalue(base)
            if not isinstance(value.ctype, StructType):
                self.error(
                    f"'.' needs a struct or union, not {value.ctype}", base.token
                )
            return value.ctype, value.expr
        return self.lvalue(base)

    def stabilize(self, expression: IntExpression) -> IntExpression:
        """Pin a value in a slot when re-emitting it would repeat a call."""

        if isinstance(expression, (IntConstant, IntLoad, SlotAddress, GlobalAddress)):
            return expression
        if not _contains_call(expression):
            return expression
        slot = self.new_temp()
        self.emit(Store(slot, expression))
        return IntLoad(slot)

    def materialize(self, expression: IntExpression) -> IntExpression:
        """Pin a value in a slot so later stores cannot change what it reads."""

        if isinstance(expression, (IntConstant, IntLoad)):
            return expression
        slot = self.new_temp()
        self.emit(Store(slot, expression))
        return IntLoad(slot)

    def materialize_float(self, expression: FloatExpression) -> FloatExpression:
        """The floating counterpart of :meth:`materialize`.

        The slot holds the full binary64 value, not the object's storage
        format, so pinning a ``float`` expression here does not round it -- C
        rounds at the assignment itself, which happens after this.
        """

        if isinstance(expression, (FloatConstant, FloatLoad)):
            return expression
        slot = self.new_temp()
        self.emit(FloatStore(slot, expression))
        return FloatLoad(slot)

    def held_now(self, value: Value) -> Value:
        """What this is at this point, whatever is done after it."""

        if isinstance(value.expr, (IntConstant, FloatConstant)):
            return value
        slot = self.new_temp()
        if is_floating(value.ctype):
            self.emit(FloatStore(slot, value.expr))
            return Value(value.ctype, FloatLoad(slot), value.null)
        self.emit(Store(slot, value.expr))
        return Value(value.ctype, IntLoad(slot), value.null)

    def pin(self, value: Value) -> Value:
        """Pin either flavour of value in a slot, keeping its C type."""

        if is_floating(value.ctype):
            return Value(value.ctype, self.materialize_float(value.expr))
        return Value(value.ctype, self.materialize(value.expr), value.null)

    # --- expressions ---

    def rvalue(self, node: Node) -> Value:
        if isinstance(node, IntLiteral):
            return Value(
                node.ctype,
                _constant(node.value),
                null=node.value == 0 and node.ctype in {INT, LONG, LLONG},
            )
        if isinstance(node, FloatLiteral):
            return Value(node.ctype, FloatConstant(node.value))
        if isinstance(node, StringLiteral):
            if self.target not in _STRING_VALUE_TARGETS:
                self.error(
                    "using a string literal as a pointer value needs the "
                    "constant bytes an image writer places after the "
                    f"code; it is not implemented for {self.target!r} "
                    "(printf of a literal is)",
                    node.token,
                )
            return Value(
                PointerType(node.element_for(self.target)),
                CStringConstant(node.bytes_for(self.target)),
            )
        if isinstance(node, Identifier):
            local = self.lookup(node.name)
            if local is None:
                if node.name == "NULL":
                    return Value(PointerType(VOID), IntConstant(0), null=True)
                if node.name in self.enumerators:
                    held = self.enumerators[node.name]
                    if isinstance(held, _KeptAs):
                        return Value(held.kept, IntConstant(int(held)))
                    # One of an enum kept as something wider than an int.
                    wide = next(
                        one for one in (INT, UINT, LLONG, ULLONG)
                        if one is ULLONG or held < 1 << (one.size * 8 - one.signed)
                    ) if held >= -(1 << 31) else LLONG
                    return Value(wide, IntConstant(held))
                if node.name in self.unit.functions:
                    ctype, address = self.function_designator(node.name, node.token)
                    return self.load(ctype, address)
                self.defined_nowhere(node.name, node.token)
                self.error(
                    f"{node.name!r} is not a declared local or parameter", node.token
                )
            return self.load(local.ctype, self.address_of(local))
        if isinstance(node, CompoundLiteral):
            return self.rvalue(self.unnamed_object(node))
        if isinstance(node, (Index, MemberAccess)):
            self.packed = None
            ctype, address = self.lvalue(node)
            if self.packed is not None:
                return self.load_bitfield(self.packed, address)
            return self.load(ctype, address)
        if isinstance(node, Unary):
            return self.unary(node)
        if isinstance(node, IncDec):
            return self.increment(node)
        if isinstance(node, Binary):
            return self.binary(node)
        if isinstance(node, Logical):
            return self.logical(node)
        if isinstance(node, Conditional):
            return self.conditional(node)
        if isinstance(node, Assignment):
            return self.assignment(node)
        if isinstance(node, Comma):
            self.discard(node.left)
            return self.rvalue(node.right)
        if isinstance(node, Cast):
            return self.cast(node)
        if isinstance(node, AlignofType):
            return Value(ULONG, IntConstant(align_of(node.ctype)))
        if isinstance(node, SizeofType):
            if varies(node.ctype):
                return Value(ULONG, self.size_as_it_runs(node.ctype, node.token))
            size = size_of(node.ctype)
            if size is None:
                self.error(
                    f"sizeof({node.ctype}) needs a complete type", node.token
                )
            return Value(ULONG, IntConstant(size))
        if isinstance(node, BytesOf):
            held = node.ctype or self.type_unevaluated(node.operand)
            return Value(ULONG, IntConstant(
                held.kept if isinstance(held, StructType) else size_of(held) or 0
            ))
        if isinstance(node, SizeofExpression):
            held = (
                None
                if isinstance(node.operand, StringLiteral)
                else self.type_unevaluated(node.operand)
            )
            if held is not None and varies(held):
                # The one `sizeof` that is worked out as the program runs
                # (C11 6.5.3.4p2): the lengths were noted when the array
                # was declared.
                return Value(ULONG, self.size_as_it_runs(held, node.token))
            return Value(ULONG, IntConstant(self.sizeof_expression(node.operand)))
        if isinstance(node, Call):
            return self.call(node)
        if isinstance(node, CallThrough):
            return self.call_through(node.target, node.arguments, node.token)
        self.error("unsupported expression", node.token)

    def discard(self, node: Node) -> None:
        """Evaluate an expression for its side effects only."""

        self.rvalue(node)

    def scalar(self, node: Node, what: str) -> Value:
        value = self.rvalue(node)
        if not is_scalar(value.ctype):
            self.error(f"{what} needs an integer or pointer value", node.token)
        return value

    def type_unevaluated(self, node: Node) -> CType:
        """The type an expression has, without the code that would evaluate it.

        What ``sizeof e`` needs, and what binding a reference needs: whether an
        argument is the object a parameter points at has to be settled before
        the argument is evaluated, because evaluating it twice would repeat
        whatever it calls.
        """

        if isinstance(node, Identifier):
            local = self.lookup(node.name)
            if local is not None:
                return local.ctype
        saved_operations = self.operations
        saved_slots = self.stack_slots
        self.operations = []
        try:
            if isinstance(node, (Index, MemberAccess)) or (
                isinstance(node, Unary) and node.operator == "*"
            ):
                ctype, _address = self.lvalue(node)
            else:
                ctype = self.rvalue(node).ctype
        finally:
            self.operations = saved_operations
            self.stack_slots = saved_slots
        return ctype

    def bound_reference(
        self, argument: Node, parameter: CType
    ) -> "IntExpression | None":
        """The address of an object C++ bound a reference parameter to.

        A header written for both languages declares such a parameter once for
        each: `REFGUID` is `const GUID &` to C++ and `const GUID *` to C, and
        py2bin reads the C branch. So `CoCreateInstance(CLSID_Thing, ...)`,
        which is correct C++, reached this stage as a `GUID` handed to a
        pointer, and was refused on a line nothing was wrong with.

        Only in C the C++ translator wrote, and only where the object is of
        exactly the type the parameter points at. In C++ that argument can mean
        nothing else - a pointer parameter is never handed an object, so the
        declaration it met was a reference. Plain C keeps the diagnostic,
        because there it is an error.
        """

        if not self.cplusplus or not isinstance(parameter, PointerType):
            return None
        wanted = parameter.target
        if not isinstance(wanted, StructType):
            return None
        if not (
            isinstance(argument, (Identifier, Index, MemberAccess))
            or (isinstance(argument, Unary) and argument.operator == "*")
        ):
            return None
        if self.type_unevaluated(argument) is not wanted:
            return None
        _held, address = self.lvalue(argument)
        return address

    def lone_member(self, held: CType, wanted: CType) -> "Member | None":
        """The one member of a struct, where it is exactly the type wanted.

        Refused where the struct's class has a conversion operator of its own:
        the translator names every one `Class__op_to_...`, and a member read
        where the program's operator was meant is a program that runs and is
        wrong. `struct Meters { long long v; operator long long() ...}` handed
        to a `long long` means the operator, not `v`.
        """

        if not isinstance(held, StructType) or not held.members:
            return None
        if len(held.members) != 1:
            return None
        only = held.members[0]
        if only.width is not None:
            return None
        if not isinstance(only.ctype, (IntegerType, FloatingType)):
            return None
        if only.ctype != wanted:
            return None
        if held.name and any(
            name.startswith(f"{held.name}__op_to_") for name in self.unit.functions
        ):
            return None
        return only

    def header_scalar(
        self, argument: Node, parameter: CType
    ) -> "IntExpression | None":
        """A one-member struct handed where a header wrote its member.

        py2bin's own COM headers write the eight-byte struct the SDK passes by
        value - `LARGE_INTEGER` - as the integer it is, because a struct passed
        by value through a foreign table is the one thing py2bin cannot spell,
        and on both Windows machines an eight-byte struct travels where an
        eight-byte integer does (IStream, in <objidl.h>). A C++ program written
        against the SDK hands the struct: `stream->Seek(zero, ...)` reached this
        stage as a struct where a `long long` was wanted. In C++ that can only
        mean its one member - no conversion of the program's own could have
        been meant, which `lone_member` checks - so the member is what is
        passed, and a pointer to such a struct is a pointer to its member.

        Only in C the translator wrote. In C somebody wrote it is an error, and
        stays one.
        """

        if not self.cplusplus:
            return None
        if isinstance(parameter, (IntegerType, FloatingType)):
            if not (
                isinstance(argument, (Identifier, Index, MemberAccess))
                or (isinstance(argument, Unary) and argument.operator == "*")
            ):
                return None
            only = self.lone_member(self.type_unevaluated(argument), parameter)
            if only is None:
                return None
            _held, address = self.lvalue(argument)
            value = self.load(
                only.ctype, _binary("add", address, IntConstant(only.offset))
            )
            return self.stored_bits(value.expr, parameter)
        if isinstance(parameter, PointerType) and isinstance(
            parameter.target, (IntegerType, FloatingType)
        ):
            if not (isinstance(argument, Unary) and argument.operator == "&"):
                return None
            held = self.type_unevaluated(argument)
            if not isinstance(held, PointerType):
                return None
            if self.lone_member(held.target, parameter.target) is None:
                return None
            return self.rvalue(argument).expr
        return None

    def sizeof_expression(self, node: Node) -> int:
        """``sizeof e`` does not evaluate ``e``; it needs only its type."""

        if isinstance(node, StringLiteral):
            # sizeof a literal is its whole array, terminator included - which
            # for a wide one is code units, not characters.
            return len(node.bytes_for(self.target))
        if isinstance(node, Identifier):
            local = self.lookup(node.name)
            if local is not None:
                size = size_of(local.ctype)
                if size is None:
                    self.error(
                        f"sizeof({node.name}) needs a complete type", node.token
                    )
                return size
            if node.name in self.unit.functions:
                # C11 6.5.3.4p1: sizeof may not be applied to a function type.
                # Without this the designator would decay and quietly answer 8.
                self.error(
                    f"sizeof({node.name}) applies sizeof to a function, which C "
                    f"does not define; write sizeof(&{node.name}) for the size "
                    "of a pointer to it",
                    node.token,
                )
        ctype = self.type_unevaluated(node)
        size = size_of(ctype)
        if size is None:
            self.error(f"sizeof needs a complete type, not {ctype}", node.token)
        return size

    def unary(self, node: Unary) -> Value:
        if node.operator == "&":
            self.packed = None
            if _reaches_an_answer(node.operand, self.type_unevaluated):
                # The object a call answered stops existing at the end of the
                # expression, so C makes the whole thing a value. Reading it
                # is fine; taking its address hands back a pointer into a slot
                # the next statement is free to reuse, and `int *p =
                # &make(11).x;` did exactly that - clang refuses it outright.
                self.error(
                    "the result of a call is not an lvalue in C, so its "
                    "address cannot be taken; keep the answer in an object "
                    "first",
                    node.token,
                )
            ctype, address = self.lvalue(node.operand)
            if self.packed is not None:
                self.error(
                    f"{self.packed.name!r} is a bitfield, which has no address "
                    f"of its own: it is some of the bits of the unit it shares. "
                    f"Copy it into an object of its own first",
                    node.token,
                )
            return Value(PointerType(ctype), address)
        if node.operator == "*":
            ctype, address = self.lvalue(node)
            return self.load(ctype, address)
        if node.operator == "!":
            value = self.scalar(node.operand, "the operand of '!'")
            if is_floating(value.ctype):
                return Value(INT, FloatCompare("eq", value.expr, FloatConstant(0.0)))
            return Value(INT, _compare("eq", value.expr, IntConstant(0)))
        value = self.rvalue(node.operand)
        if not is_arithmetic(value.ctype):
            self.error(
                f"unary {node.operator!r} needs an arithmetic operand, not "
                f"{value.ctype}",
                node.token,
            )
        if is_floating(value.ctype):
            if node.operator == "~":
                self.error(
                    f"unary '~' needs an integer operand, not {value.ctype}",
                    node.token,
                )
            if node.operator == "+":
                return value
            return Value(value.ctype, FloatUnary("neg", value.expr))
        ctype = promote(value.ctype)
        expression = self.fit(value.expr, ctype)
        if node.operator == "+":
            return Value(ctype, expression)
        if node.operator == "-":
            if isinstance(expression, IntConstant):
                return Value(ctype, self.fit(IntConstant(_s64(-expression.value)), ctype))
            return Value(ctype, self.fit(IntUnary("neg", expression), ctype))
        if isinstance(expression, IntConstant):
            return Value(ctype, self.fit(IntConstant(_s64(~expression.value)), ctype))
        return Value(ctype, self.fit(IntUnary("invert", expression), ctype))

    def increment(self, node: IncDec) -> Value:
        if _reaches_an_answer(node.operand, self.type_unevaluated):
            # Same rule as assignment: `make(3).x++` writes through a value,
            # which C does not have. The read is accepted, so the write has to
            # be turned away by name.
            self.error(
                "the result of a call is not an lvalue in C, so nothing can "
                "be incremented through it; keep the answer in an object "
                "first",
                node.token,
            )
        self.packed = None
        ctype, address = self.lvalue(node.operand)
        if self.packed is not None:
            return self.increment_bitfield(node, self.packed, address)
        if isinstance(ctype, ArrayType):
            self.error("an array cannot be incremented", node.token)
        address = self.stabilize(address)
        step = 1
        if isinstance(ctype, FloatingType):
            # C's ++ adds 1 to a floating object too, and the result is rounded
            # back into the object exactly as an assignment would round it.
            old_slot = self.new_temp()
            self.emit(FloatStore(old_slot, self.load(ctype, address).expr))
            operator = "add" if node.operator == "++" else "sub"
            updated = self.narrow(
                FloatBinary(operator, FloatLoad(old_slot), FloatConstant(1.0)), ctype
            )
            new_slot = self.new_temp()
            self.emit(FloatStore(new_slot, updated))
            self.emit(
                HeapStore(
                    address,
                    FloatBits(FloatLoad(new_slot), ctype.size),
                    ctype.size,
                )
            )
            return Value(ctype, FloatLoad(old_slot if not node.prefix else new_slot))
        if isinstance(ctype, PointerType):
            element = size_of(ctype.target)
            if element is None:
                self.error(
                    f"cannot step a {ctype}: {ctype.target} is an incomplete type"
                    + (
                        "; a pointer to an array whose length varies is "
                        "stepped with `p = p + 1`"
                        if varies(ctype.target)
                        else ""
                    ),
                    node.token,
                )
            step = element
        elif not is_arithmetic(ctype):
            self.error(f"{ctype} cannot be incremented", node.token)
        old_slot = self.new_temp()
        self.emit(Store(old_slot, self.load(ctype, address).expr))
        operator = "add" if node.operator == "++" else "sub"
        updated = self.fit(
            _binary(operator, IntLoad(old_slot), IntConstant(step)), ctype
        )
        new_slot = self.new_temp()
        self.emit(Store(new_slot, updated))
        self.emit(HeapStore(address, IntLoad(new_slot), size_of(ctype)))
        return Value(ctype, IntLoad(old_slot if not node.prefix else new_slot))

    def binary(self, node: Binary) -> Value:
        if node.operator in {"==", "!=", "<", "<=", ">", ">="}:
            return self.comparison(node)
        left = self.rvalue(node.left)
        right = self.rvalue(node.right)
        return self.apply(node.operator, left, right, node.token)

    def apply(self, operator: str, left: Value, right: Value, token: Token) -> Value:
        if operator in {"+", "-"} and (
            isinstance(left.ctype, PointerType) or isinstance(right.ctype, PointerType)
        ):
            return self.pointer_arithmetic(operator, left, right, token)
        if not is_arithmetic(left.ctype) or not is_arithmetic(right.ctype):
            self.error(
                f"{operator!r} needs arithmetic operands, not {left.ctype} and "
                f"{right.ctype}",
                token,
            )
        if is_floating(left.ctype) or is_floating(right.ctype):
            names = {"+": "add", "-": "sub", "*": "mul", "/": "div"}
            if operator not in names:
                self.error(
                    f"{operator!r} needs integer operands; C does not define it for "
                    f"{left.ctype} and {right.ctype}",
                    token,
                )
            ctype = arithmetic_conversions(left.ctype, right.ctype)
            # Worked out as doubles and rounded to the type each time. One
            # operation on two floats done that way is the float's own answer:
            # a double has more than twice the digits, so the second rounding
            # never moves the first.
            return Value(ctype, self.narrow(
                FloatBinary(
                    names[operator], self.widened(left, ctype), self.widened(right, ctype)
                ), ctype
            ))
        if operator in {"<<", ">>"}:
            ctype = promote(left.ctype)
            value = self.fit(left.expr, ctype)
            count = self.fit(right.expr, promote(right.ctype))
            if operator == "<<":
                name = "lshift"
            else:
                name = "rshift" if ctype.signed else "urshift"
            return Value(ctype, self.fit(_binary(name, value, count), ctype))
        ctype = usual_conversions(left.ctype, right.ctype)
        first = self.fit(left.expr, ctype)
        second = self.fit(right.expr, ctype)
        names = {
            "+": "add",
            "-": "sub",
            "*": "mul",
            "&": "and",
            "|": "or",
            "^": "xor",
        }
        if operator in names:
            return Value(ctype, self.fit(_binary(names[operator], first, second), ctype))
        if operator in {"/", "%"}:
            if _value_of(second) == 0:
                self.error("division by zero", token)
            signed = ctype.signed
            name = {
                ("/", True): "sdiv",
                ("/", False): "udiv",
                ("%", True): "smod",
                ("%", False): "umod",
            }[(operator, signed)]
            return Value(ctype, self.fit(_binary(name, first, second), ctype))
        self.error(f"unsupported binary operator {operator!r}", token)

    def pointer_arithmetic(
        self, operator: str, left: Value, right: Value, token: Token
    ) -> Value:
        if isinstance(left.ctype, PointerType) and isinstance(
            right.ctype, PointerType
        ):
            if operator != "-":
                self.error("two pointers cannot be added", token)
            if not compatible(left.ctype, right.ctype):
                self.error(
                    f"cannot subtract {right.ctype} from {left.ctype}", token
                )
            difference = _binary("sub", left.expr, right.expr)
            if varies(left.ctype.target):
                return Value(
                    LLONG,
                    _binary(
                        "sdiv",
                        difference,
                        self.size_as_it_runs(left.ctype.target, token),
                    ),
                )
            element = size_of(left.ctype.target)
            if not element:
                self.error(
                    "pointer subtraction needs a complete element type", token
                )
            return Value(LLONG, _binary("sdiv", difference, IntConstant(element)))
        pointer, count = (left, right)
        if not isinstance(pointer.ctype, PointerType):
            pointer, count = right, left
            if operator == "-":
                self.error("an integer minus a pointer is not valid C", token)
        if not is_integer(count.ctype):
            self.error(
                f"a pointer can only be offset by an integer, not {count.ctype}",
                token,
            )
        if varies(pointer.ctype.target):
            # A row of `int a[n][m]` is m ints, and m is a number the frame
            # holds: the step is multiplied out as the program runs.
            count = Value(count.ctype, self.materialize(count.expr))
            width: IntExpression = self.size_as_it_runs(pointer.ctype.target, token)
        else:
            element = size_of(pointer.ctype.target)
            if element is None:
                self.error(
                    f"cannot do arithmetic on {pointer.ctype}: "
                    f"{pointer.ctype.target} is "
                    "an incomplete type whose size py2bin does not know",
                    token,
                )
            width = IntConstant(element)
        scaled = _binary("mul", count.expr, width)
        name = "add" if operator == "+" else "sub"
        return Value(pointer.ctype, _binary(name, pointer.expr, scaled))

    def comparison(self, node: Binary) -> Value:
        left = self.rvalue(node.left)
        right = self.rvalue(node.right)
        names = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
        name = names[node.operator]
        if isinstance(left.ctype, PointerType) or isinstance(right.ctype, PointerType):
            first, second = left, right
            if left.null and isinstance(right.ctype, PointerType):
                first = Value(right.ctype, IntConstant(0))
            elif right.null and isinstance(left.ctype, PointerType):
                second = Value(left.ctype, IntConstant(0))
            elif not (
                isinstance(left.ctype, PointerType)
                and isinstance(right.ctype, PointerType)
                and compatible(left.ctype, right.ctype)
            ):
                self.error(
                    f"cannot compare {left.ctype} with {right.ctype}; a pointer "
                    "compares with a compatible pointer or with NULL",
                    node.token,
                )
            if name not in {"eq", "ne"}:
                name = "u" + name  # addresses are unsigned
            return Value(INT, _compare(name, first.expr, second.expr))
        if not is_arithmetic(left.ctype) or not is_arithmetic(right.ctype):
            self.error(
                f"cannot compare {left.ctype} with {right.ctype}", node.token
            )
        if is_floating(left.ctype) or is_floating(right.ctype):
            # An IEEE comparison has four outcomes, and the backends give the
            # unordered one its own handling: every ordering below is false
            # when either operand is a NaN, and only '!=' is true.
            common = arithmetic_conversions(left.ctype, right.ctype)
            return Value(INT, FloatCompare(
                name, self.widened(left, common), self.widened(right, common)
            ))
        ctype = usual_conversions(left.ctype, right.ctype)
        if not ctype.signed and ctype.size == 8 and name not in {"eq", "ne"}:
            # Only a 64-bit unsigned type needs the unsigned condition codes:
            # everything narrower is zero-extended into a non-negative i64.
            name = "u" + name
        return Value(
            INT,
            _compare(name, self.fit(left.expr, ctype), self.fit(right.expr, ctype)),
        )

    def logical(self, node: Logical) -> Value:
        slot = self.new_temp()
        end = self.new_label("logic_end")
        left = self.scalar(node.left, f"the left operand of {node.operator!r}")
        if node.operator == "&&":
            self.emit(Store(slot, IntConstant(0)))
            self.emit(JumpIfFalse(self.truth(left), end))
            right = self.scalar(node.right, "the right operand of '&&'")
            self.emit(JumpIfFalse(self.truth(right), end))
            self.emit(Store(slot, IntConstant(1)))
        else:
            taken = self.new_label("logic_true")
            other = self.new_label("logic_right")
            self.emit(Store(slot, IntConstant(0)))
            self.emit(JumpIfFalse(self.truth(left), other))
            self.emit(Jump(taken))
            self.emit(Label(other))
            right = self.scalar(node.right, "the right operand of '||'")
            self.emit(JumpIfFalse(self.truth(right), end))
            self.emit(Label(taken))
            self.emit(Store(slot, IntConstant(1)))
        self.emit(Label(end))
        return Value(INT, IntLoad(slot))

    def conditional(self, node: Conditional) -> Value:
        """``a ? b : c``, with only the selected arm evaluated.

        Each arm stores its own canonical value into one slot and the common
        type is applied once at the merge point. That is equivalent to
        converting each arm separately -- the common type is never narrower
        than either arm -- and it means the arms can be lowered in the order C
        requires instead of both being evaluated to pick between them.

        Whether the slot holds an integer or a double is only known once BOTH
        arms have been lowered, so each arm's store is emitted as a placeholder
        and rewritten in place afterwards. Rewriting rather than re-lowering is
        what keeps each arm evaluated exactly once.
        """

        test = self.scalar(node.test, "the condition of '?:'")
        otherwise = self.new_label("select_else")
        end = self.new_label("select_end")
        slot = self.new_temp()
        self.emit(JumpIfFalse(self.truth(test), otherwise))
        body = self.rvalue(node.body)
        body_store = len(self.operations)
        self.emit(Store(slot, IntConstant(0)))
        self.emit(Jump(end))
        self.emit(Label(otherwise))
        alternative = self.rvalue(node.alternative)
        alternative_store = len(self.operations)
        self.emit(Store(slot, IntConstant(0)))
        self.emit(Label(end))
        if isinstance(body.ctype, VoidType) or isinstance(alternative.ctype, VoidType):
            if not (
                isinstance(body.ctype, VoidType)
                and isinstance(alternative.ctype, VoidType)
            ):
                self.error(
                    "one arm of '?:' has a value and the other does not", node.token
                )
            return Value(VOID, IntConstant(0))
        if is_arithmetic(body.ctype) and is_arithmetic(alternative.ctype):
            result: CType = arithmetic_conversions(body.ctype, alternative.ctype)
        elif isinstance(body.ctype, PointerType) and alternative.null:
            result = body.ctype
        elif isinstance(alternative.ctype, PointerType) and body.null:
            result = alternative.ctype
        elif (
            isinstance(body.ctype, PointerType)
            and isinstance(alternative.ctype, PointerType)
            and compatible(body.ctype, alternative.ctype)
        ):
            result = (
                alternative.ctype
                if isinstance(body.ctype.target, VoidType)
                else body.ctype
            )
        else:
            self.error(
                f"the arms of '?:' have incompatible types {body.ctype} and "
                f"{alternative.ctype}",
                node.token,
            )
        # Now that the common type is known, give each arm's placeholder store
        # the form that type needs. A floating result keeps the full binary64
        # value in the slot, so an integer arm is converted here and a 'float'
        # arm is not rounded -- the extra precision is removed later, where C
        # says it must be.
        for index, arm in ((body_store, body), (alternative_store, alternative)):
            if is_floating(result):
                self.operations[index] = FloatStore(slot, self.widen(arm))
            else:
                self.operations[index] = Store(slot, arm.expr)
        if is_floating(result):
            return Value(result, FloatLoad(slot))
        return Value(result, self.fit(IntLoad(slot), result))

    def cast(self, node: Cast) -> Value:
        value = self.rvalue(node.operand)
        target = node.ctype
        if isinstance(target, VoidType):
            return Value(VOID, IntConstant(0))
        if isinstance(target, ArrayType):
            self.error("a cast cannot name an array type", node.token)
        if isinstance(target, StructType):
            # The number was taken for the address of one, and read there.
            self.error(f"a cast cannot make a {target}; C casts to numbers and pointers", node.token)
        if isinstance(target, OpaqueType):
            self.error(f"a cast cannot name the incomplete type {target}", node.token)
        if (
            self.cplusplus
            and isinstance(value.ctype, StructType)
            and isinstance(target, PointerType)
            and isinstance(target.target, StructType)
            and _way_to_a_base(value.ctype, str(target.target.name)) is not None
        ):
            # An object bound to a reference to its base, which is a pointer
            # here: no C++ cast makes a pointer of an object, so what is meant
            # is where it stands.
            value = Value(PointerType(value.ctype), value.expr)
        if not is_scalar(value.ctype):
            self.error(
                f"cannot cast a value of type {value.ctype} to {target}", node.token
            )
        if isinstance(target, FloatingType):
            if not is_arithmetic(value.ctype):
                self.error(
                    f"cannot cast {value.ctype} to {target}; C has no conversion "
                    "between a pointer and a floating type",
                    node.token,
                )
            # A cast is one of the places C requires the extra precision to go.
            return Value(target, self.as_floating(value, target))
        if isinstance(target, IntegerType):
            if isinstance(value.ctype, FloatingType):
                return Value(target, self.to_integer(value.expr, target))
            return Value(target, self.fit(value.expr, target))
        if isinstance(value.ctype, FloatingType):
            self.error(
                f"cannot cast {value.ctype} to {target}; C has no conversion "
                "between a floating type and a pointer",
                node.token,
            )
        self.check_convention_kept(value.ctype, target, node.token, "this cast")
        moved = None if value.null else self.moved_to_a_base(value, target)
        return Value(target, value.expr if moved is None else moved, null=value.null)

    def moved_to_a_base(self, value: Value, target: PointerType) -> "IntExpression | None":
        """The address a C++ cast between a class and a base of it answers.

        A first base is where the object is. A later one is a member further
        along, and a shared one is wherever the object's pointer to it says;
        taken from the cast alone, the pointer had the right type and named
        the wrong bytes. A null pointer stays null. None where the two are one
        address, or are not a class and its base.
        """

        if not (
            self.cplusplus
            and isinstance(value.ctype, PointerType)
            and isinstance(value.ctype.target, StructType)
            and isinstance(target.target, StructType)
        ):
            return None
        held, wanted = value.ctype.target, target.target
        if held is wanted or held.name == wanted.name:
            return None
        up = _way_to_a_base(held, str(wanted.name))
        down = _way_to_a_base(wanted, str(held.name)) if up is None else None
        way = up or down
        if way is None or way == (0,) or (up is None and len(way) > 1):
            # Down from a shared base there is no fixed way, and C++ has no
            # such cast.
            return None
        address = self.materialize(value.expr)
        slot = self.new_temp()
        self.emit(Store(slot, IntConstant(0)))
        end = self.new_label("no_object")
        self.emit(JumpIfFalse(IntCompare("ne", address, IntConstant(0)), end))
        reached: IntExpression = address
        for place, offset in enumerate(way):
            if place:
                reached = self.materialize(HeapLoad(reached, 8))
            if offset:
                reached = IntBinary("add" if up is not None else "sub", reached, IntConstant(offset))
        self.emit(Store(slot, reached))
        self.emit(Label(end))
        return IntLoad(slot)

    def copy_struct(
        self,
        ctype: "StructType",
        address: IntExpression,
        node: Assignment,
        given: "Value | None" = None,
    ) -> Value:
        """Copy a whole struct or union, one aligned word at a time.

        C assigns aggregates by value. The source and destination are distinct
        objects here (C leaves overlapping assignment through pointers to
        memmove), so a straight forward copy is correct. Both are aligned to
        the type's own alignment, so the copy uses the widest unit that
        alignment allows and finishes any remainder with narrower stores.
        """

        source = self.rvalue(node.value) if given is None else given
        if not isinstance(source.ctype, StructType) or source.ctype is not ctype:
            self.error(
                f"this assignment needs {ctype}, but this is {source.ctype}",
                node.token,
            )
        if self.copied_by_code(
            ctype, address, source.expr, node.token, construct=False,
            taken=self.takes_from(node.value),
        ):
            return Value(ctype, address)
        return Value(ctype, self.copy_bytes(ctype, address, source.expr))

    def copied_by_code(
        self,
        ctype: CType,
        destination: IntExpression,
        source: IntExpression,
        token: Token,
        *,
        construct: bool,
        taken: bool = False,
    ) -> bool:
        """Copy an object of a class that copies by its own code, by that code.

        The C++ translator says which structs those are and what copies them:
        a class with a copy constructor or an assignment of its own, one
        holding such a class, and one with a table pointer, which a copy has
        to point at its own class's table. Their bytes copied are two objects
        sharing whatever the first owned, or an object answering virtual calls
        as the class it was copied from - built and run without a word. So
        the copy is a call: to the copy constructor where the object is being
        made (`construct`, an initialiser, a parameter, an answer) and to the
        assignment where it already exists. False where the struct is not
        one of those, and its bytes are the copy.
        """

        if not isinstance(ctype, StructType) or ctype.name not in self.unit.owning:
            return False
        copies, assigns = self.unit.owning[ctype.name]
        if taken and ctype.name in self.unit.moves:
            copies, assigns = self.unit.moves[ctype.name][:2]
        named = copies if construct else assigns
        function = self.unit.functions.get(named)
        if function is None or function.body is None:
            self.error(
                f"struct {ctype.name} is copied here, and the "
                f"{'copy constructor' if construct else 'assignment'} that "
                f"copies one, {named}(), is not defined in this translation unit",
                token,
            )
        destination = self.materialize(destination)
        source = self.materialize(source)
        if (
            taken
            and ctype.name in self.unit.moves
            and ctype.alignment > 1
            and len(function.parameters) == 2
            and function.parameters[1][1].startswith(_HANDED_BY_VALUE)
        ):
            # `T &operator=(T other)`, which builds its parameter itself: see
            # :meth:`handed_to_take`.
            source = self.materialize(IntBinary("add", source, IntConstant(1)))
        self.lower_callee(function)
        self.emit(
            Store(self.new_temp(), IRCall(named, (destination, source)))
        )
        return True

    def taken(self, node: "Node | None") -> bool:
        """Whether this address is of an object that may be taken from.

        One `std::move` was asked for, or a temporary: an object the
        translator gave a name to because C has no place for one without,
        which nothing in the program can reach again. The name it gives what
        a call answers by reference is followed to the call. A pointer the
        program declared is not, whatever it was made from: `T &&r =
        std::move(x);` names an object, and a copy of `r` is a copy.
        """

        while node is not None:
            if isinstance(node, Cast):
                node = node.operand
            elif isinstance(node, Comma):
                node = node.right
            elif isinstance(node, Call):
                return node.name.startswith(_TAKEN)
            elif isinstance(node, Unary) and node.operator == "&":
                return self.takes_from(node.operand)
            elif isinstance(node, Identifier):
                held = self.lookup(node.name)
                if held is not None and isinstance(held.ctype, StructType):
                    # The object itself, where a reference to it goes.
                    return self.takes_from(node)
                return held is not None and (
                    held.taken or held.handed_on in ("m", "t")
                )
            else:
                return False
        return False

    def takes_from(self, node: "Node | None") -> bool:
        """The same of an object, where :meth:`taken` is asked of an address."""

        if isinstance(node, Unary) and node.operator == "*":
            return self.taken(node.operand)
        if isinstance(node, MemberAccess):
            # A part of one that may be taken from: its base, which a move
            # constructor hands to the base's, or a member of it.
            return (
                self.taken(node.base) if node.through_pointer else self.takes_from(node.base)
            )
        if isinstance(node, Identifier):
            held = self.lookup(node.name)
            if held is not None and held.handed_on:
                return held.handed_on in ("m", "t")
            return (
                held is not None
                and node.name.startswith(_A_TEMPORARY)
                and not held.static
                and (
                    isinstance(held.ctype, StructType)
                    # A number made for a `const int &` to bind to.
                    or node.name.startswith(_BOUND_HERE)
                    and not node.name.startswith(_BOUND_HERE + "kept_")
                )
            )
        return False

    def moving_call(self, node: Call) -> Call:
        """The call that moves, where `node` is one that would copy.

        A call to what copies a class whose objects can be moved, handed one
        that may be taken from. A call to a container's member that has
        another beside it for such an object. And the copy a function makes
        of a parameter it takes by value, which is made as the caller said:
        see :meth:`handed_to_take`.
        """

        beside = self.unit.taking.get(node.name)
        if beside is not None:
            # The one that takes the most of what may be taken.
            for places, ahead, named in sorted(
                beside, key=lambda one: len(one[0]), reverse=True
            ):
                if max(places) < len(node.arguments) and all(
                    self.taken(node.arguments[place]) for place in places
                ):
                    given = list(node.arguments)
                    if ahead is not None:
                        given.insert(ahead, IntLiteral(node.token, 0, INT))
                    return Call(node.token, named, given)
            return node
        copier = self.unit.copiers.get(node.name)
        if copier is None or len(node.arguments) != 2:
            return node
        tag, construct = copier
        if tag not in self.unit.moves:
            return node
        source = node.arguments[1]
        if (
            construct
            and isinstance(source, Identifier)
            and source.name.startswith(_HANDED_BY_VALUE)
        ):
            return Call(node.token, self.unit.moves[tag][3], node.arguments)
        if self.taken(source):
            return Call(
                node.token, self.unit.moves[tag][0 if construct else 1], node.arguments
            )
        return node

    def a_temporary(self, node: Node) -> bool:
        """Whether this address is of a temporary, and not of a moved object."""

        while isinstance(node, Cast):
            node = node.operand
        if (
            isinstance(node, Unary)
            and node.operator == "&"
            and isinstance(node.operand, Unary)
            and node.operand.operator == "*"
        ):
            return self.a_temporary(node.operand.operand)
        if isinstance(node, Identifier):
            if node.name.startswith(_OWNED):
                return True
            held = self.lookup(node.name)
            if not node.name.startswith(_HANDED_BY_VALUE):
                # The object itself, where its address is what goes.
                return (
                    held is not None
                    and isinstance(held.ctype, StructType)
                    and held.handed_on in ("", "t")
                    and self.takes_from(node)
                )
            return held is not None and held.in_place and held.handed_on in ("", "t")
        if not (
            isinstance(node, Unary)
            and node.operator == "&"
            and isinstance(node.operand, Identifier)
            and self.takes_from(node.operand)
        ):
            return False
        held = self.lookup(node.operand.name)
        return held is not None and held.handed_on in ("", "t")

    def built_in_place(self, function: Function, node: Call) -> Function:
        """`function`, in the form whose parameters are what it is handed.

        A temporary given to a parameter taken by value is that parameter:
        C++ builds it where the function will use it, makes no copy and no
        move, and takes it apart at the end of the statement the call is in.
        A function here is handed an address and builds its parameter from
        it, which is one object too many - so a call handed a temporary is
        of a second form of the function, lowered from the same body, where
        the parameter's name is the temporary itself. The caller, which has
        it taken apart already, goes on doing that.
        """

        if function.body is None:
            return function
        places = [
            f"{place}{self.handed_as(name, argument)}"
            for place, ((ctype, name), argument) in enumerate(
                zip(function.parameters, node.arguments)
            )
            if name.startswith(_HANDED_BY_VALUE)
            and isinstance(ctype, PointerType)
            and isinstance(ctype.target, StructType)
            and ctype.target.name in self.unit.owning
            and (
                name.startswith((_HANDED_ON, _HANDED_TO_READ))
                or self.a_temporary(argument)
            )
            # By reference, and what may be taken from still may be there.
            or name.startswith(_FORWARDED)
            and isinstance(ctype, PointerType)
            and isinstance(ctype.target, StructType)
            and self.taken(argument)
        ]
        if not places:
            return function
        named = f"{function.name}{_IN_PLACE}{'_'.join(places)}"
        held = self.placed.get(named)
        if held is None:
            held = dataclasses.replace(function, name=named)
            self.placed[named] = held
        return held

    def handed_as(self, name: str, argument: Node) -> str:
        """How a parameter in place was handed over, where it is handed on."""

        if name.startswith(_FORWARDED):
            return "t" if self.a_temporary(argument) else "m"
        if name.startswith(_HANDED_TO_READ):
            return "l"
        if not name.startswith(_HANDED_ON):
            return ""
        if self.a_temporary(argument):
            return "t"
        if isinstance(argument, Identifier) and argument.name.startswith(_HANDED_BY_VALUE):
            held = self.lookup(argument.name)
            return held.handed_on or "l" if held is not None else "l"
        return "m" if self.taken(argument) else "l"

    def note_what_is_in_place(self, function: Function) -> None:
        """Mark the parameters of a form `built_in_place` made."""

        if _IN_PLACE not in function.name:
            return
        for place in function.name.rsplit(_IN_PLACE, 1)[1].split("_"):
            index = place.rstrip("lmt")
            held = self.lookup(function.parameters[int(index)][1])
            assert held is not None
            held.in_place = not function.parameters[int(index)][1].startswith(_FORWARDED)
            held.handed_on = place[len(index):]

    def already_in_place(self, node: Call) -> bool:
        """Whether this call builds, or takes apart, a parameter in place."""

        if len(node.arguments) == 1 and node.name.endswith("__dtor"):
            whole = node.arguments[0]
            if not (isinstance(whole, Unary) and whole.operator == "&"):
                return False
            whole = whole.operand
            while isinstance(whole, MemberAccess) and not whole.through_pointer:
                whole = whole.base
            if not isinstance(whole, Identifier):
                return False
            held = self.lookup(whole.name)
            return held is not None and held.in_place and held.indirect
        if len(node.arguments) != 2 or not isinstance(node.arguments[1], Identifier):
            return False
        if not node.arguments[1].name.startswith(_HANDED_BY_VALUE):
            return False
        copier = self.unit.copiers.get(node.name)
        if node.name not in _BUILT_FROM_ANOTHER and not (copier and copier[1]):
            return False
        held = self.lookup(node.arguments[1].name)
        return held is not None and held.in_place

    def handed_to_take(self, name: str, ctype: CType, argument: Node) -> bool:
        """Whether an argument is one the function may take from.

        A parameter taken by value is the function's own object, and the
        function is what builds it - from what it was handed, which is an
        address. Whether to copy or to move is the caller's to say, and it
        says it in the address: an object is never at an odd one, so one
        that is odd is the object below it, to be taken from.
        """

        return (
            name.startswith(_HANDED_BY_VALUE)
            and isinstance(ctype, PointerType)
            and isinstance(ctype.target, StructType)
            and ctype.target.name in self.unit.moves
            and ctype.target.alignment > 1
            and not name.startswith((_HANDED_ON, _HANDED_TO_READ))
            and self.taken(argument)
            and not self.a_temporary(argument)
        )

    def copy_bytes(
        self, ctype: "StructType", address: IntExpression, source: IntExpression
    ) -> IntExpression:
        """Copy an object's bytes to another address, and answer where.

        Split out from the assignment above because passing an aggregate to a
        function and answering with one are the same copy under different
        names - the object is at an address, and its bytes have to end up at
        another one.
        """

        destination = self.stabilize(address)
        origin = self.stabilize(source)
        # An empty class has a size and nothing to copy, and what stands at
        # its one byte may be a member of the object it is the base of.
        remaining = ctype.kept
        offset = 0
        while remaining:
            unit = 8 if remaining >= 8 and ctype.alignment >= 8 else (
                4 if remaining >= 4 and ctype.alignment >= 4 else (
                    2 if remaining >= 2 and ctype.alignment >= 2 else 1
                )
            )
            self.emit(
                HeapStore(
                    IntBinary("add", destination, IntConstant(offset)),
                    HeapLoad(
                        IntBinary("add", origin, IntConstant(offset)), unit, False
                    ),
                    unit,
                )
            )
            offset += unit
            remaining -= unit
        return destination

    def load_bitfield(self, member: Member, address: IntExpression) -> Value:
        """Read the bits this member owns out of the unit it shares.

        Shifted down, masked to its width, and - for a signed one - given
        back the sign C says those bits carry. Without that last step a
        `signed int f : 3` holding -1 would read as 7.
        """

        held = member.ctype
        size = size_of(held) or 1
        unit = self.load(held, address).expr
        shifted = (
            _binary("urshift", unit, IntConstant(member.bit))
            if member.bit
            else unit
        )
        mask = (1 << member.width) - 1
        value = _binary("and", shifted, IntConstant(mask))
        if held.signed and member.width < size * 8:
            # The field's own sign bit, brought back: `(v ^ s) - s` where `s`
            # is that bit. Written this way because it is two instructions
            # and needs no branch.
            sign = 1 << (member.width - 1)
            value = _binary(
                "sub", _binary("xor", value, IntConstant(sign)), IntConstant(sign)
            )
        # What it holds fits an int, and so it is one in arithmetic whatever
        # it was declared: `g.lo - 6` on an `unsigned lo : 3` is negative.
        as_read = INT if member.width < INT.size * 8 else held
        return Value(as_read, self.from_bits(value, held))

    def assign_bitfield(
        self,
        node: Assignment,
        member: Member,
        address: IntExpression,
        given: "Value | None" = None,
    ) -> Value:
        """Write this member's bits, leaving the rest of the unit alone.

        Read, clear, or in, store. C says the value is truncated to the
        field's width, and the result of the assignment is what was stored -
        so the answer is read back out rather than being what was written.
        """

        held = member.ctype
        address = self.stabilize(address)
        if node.operator == "=":
            value = self.rvalue(node.value) if given is None else given
            stored = self.assign_convert(value, held, node.token, "this assignment")
        else:
            current = self.load_bitfield(member, address)
            operand = self.rvalue(node.value) if given is None else given
            combined = self.apply(node.operator[:-1], current, operand, node.token)
            stored = self.assign_convert(
                combined, held, node.token, "this compound assignment"
            )
        return self.store_bitfield(stored, member, address)

    def increment_bitfield(
        self, node: IncDec, member: Member, address: IntExpression
    ) -> Value:
        """`++g.lo`, in the member's own bits and none of its neighbour's."""

        address = self.stabilize(address)
        before = self.load_bitfield(member, address)
        old_slot = self.new_temp()
        self.emit(Store(old_slot, before.expr))
        old = Value(before.ctype, IntLoad(old_slot))
        stepped = self.apply(
            node.operator[0], old, Value(INT, IntConstant(1)), node.token
        )
        stored = self.assign_convert(stepped, member.ctype, node.token, "this increment")
        after = self.store_bitfield(stored, member, address)
        return after if node.prefix else old

    def store_bitfield(
        self, stored: IntExpression, member: Member, address: IntExpression
    ) -> Value:
        held = member.ctype
        mask = (1 << member.width) - 1
        bits = self.materialize(self.stored_bits(stored, held))
        unit = self.load(held, address).expr
        kept = _binary("and", unit, IntConstant(~(mask << member.bit)))
        put = _binary(
            "lshift", _binary("and", bits, IntConstant(mask)), IntConstant(member.bit)
        )
        self.emit(
            HeapStore(address, _binary("or", kept, put), size_of(held))
        )
        return self.load_bitfield(member, address)

    def assignment(self, node: Assignment) -> Value:
        self.packed = None
        if _reaches_an_answer(node.target, self.type_unevaluated):
            # Reading `make().x` is C; writing to it is not, and now that the
            # read is accepted the write has to be turned away by name rather
            # than by the member access failing to find an lvalue.
            self.error(
                "the result of a call is not an lvalue in C, so nothing can be "
                "assigned through it; keep the answer in an object first",
                node.token,
            )
        # What is assigned is worked out ahead of where it goes: C++ says so
        # and C allows it. `ids[name] = ids.size()` puts `name` in the map to
        # find the place, and the size is the one before it did.
        given: "Value | None" = None
        if not isinstance(
            node.value, (IntLiteral, FloatLiteral, StringLiteral)
        ) and _does_something(node.target):
            given = self.held_now(self.rvalue(node.value))
            self.packed = None
        ctype, address = self.lvalue(node.target)
        if self.packed is not None:
            return self.assign_bitfield(node, self.packed, address, given)
        if isinstance(ctype, ArrayType):
            self.error("an array is not assignable", node.token)
        address = self.stabilize(address)
        if isinstance(ctype, StructType):
            if node.operator != "=":
                self.error(
                    f"{node.operator} is not defined for {ctype}", node.token
                )
            return self.copy_struct(ctype, address, node, given)
        if node.operator == "=":
            value = self.rvalue(node.value) if given is None else given
            stored = self.assign_convert(
                value, ctype, node.token, "this assignment"
            )
        else:
            current = self.load(ctype, address)
            operand = self.rvalue(node.value) if given is None else given
            combined = self.apply(node.operator[:-1], current, operand, node.token)
            stored = self.assign_convert(
                combined, ctype, node.token, "this compound assignment"
            )
        # The stored expression may read the very object about to be written, so
        # it has to be pinned before the store rather than recomputed after it.
        if is_floating(ctype):
            stored = self.materialize_float(stored)
        else:
            stored = self.materialize(stored)
        self.emit(HeapStore(address, self.stored_bits(stored, ctype), size_of(ctype)))
        return Value(ctype, stored)

    # --- calls ---

    def function_designator(
        self, name: str, token: Token
    ) -> tuple[CType, IntExpression]:
        """The type and the runtime entry address of the function ``name``.

        Naming a function without calling it is what makes a function pointer,
        so this is also where the body is lowered: nothing else would have
        pulled it into the module, and the address of a body that was never
        emitted would point at whatever followed it.
        """

        function = self.unit.functions[name]
        if not self.calls_are_real:
            self.error(
                f"taking the address of {name!r} needs a real machine call, and "
                f"the call ABI is not implemented for target {self.target!r}; "
                "the compiler inlines calls there instead",
                token,
            )
        if function.body is None:
            self.error(
                f"{name!r} is declared but never defined, so it has no address; "
                "py2bin has no linker, and every function a program uses has to "
                "be defined in this translation unit",
                token,
            )
        if name == "main":
            self.error(
                "main() is the process entry point and its 'return' exits the "
                "process, so py2bin does not let a program take its address",
                token,
            )
        limit = self.argument_limit()
        if len(function.parameters) > limit:
            self.error(
                f"{name}() takes {len(function.parameters)} parameters; py2bin's "
                f"call ABI passes at most {limit} arguments in "
                "registers and does not implement stack arguments",
                token,
            )
        self.lower_callee(function)
        ctype = FunctionType(
            function.result,
            tuple(item for item, _name in function.parameters),
            function.convention,
        )
        return ctype, FunctionAddress(function.name)


    def math_of_another_width(self, node: Call) -> "Value | None":
        """``sqrtl(x)`` and ``sinf(x)``: a <math.h> function by its other names.

        C gives every function of <math.h> three names - `sqrt` for double,
        `sqrtf` for float and `sqrtl` for long double - and here the three
        are one computation: every floating expression is worked out in
        double precision, and long double has the format of double. So the
        name with a suffix is the name without it, answering the type the
        suffix says. Only for a function <math.h> itself provides, and only
        where the program has not declared the longer name to mean something.
        """

        suffix = node.name[-1:]
        if suffix not in ("l", "f") or len(node.name) < 2:
            return None
        if (
            node.name in self.unit.functions
            or node.name in self.unit.externs
            or self.lookup(node.name) is not None
        ):
            return None
        plain = node.name[:-1]
        if self.lookup(plain) is not None or not self.of_doubles(plain):
            return None
        self.width_settled = True
        value = self.call(Call(node.token, plain, list(node.arguments)))
        if value.ctype != DOUBLE:
            return None
        if suffix == "l":
            return Value(LONG_DOUBLE, value.expr)
        return Value(FLOAT, self.narrow(value.expr, FLOAT))

    def of_doubles(self, name: str) -> bool:
        """Whether this is a function of <math.h>: doubles in, a double out,
        and not one the program wrote or declared itself."""

        known = self.unit.functions.get(name)
        if known is not None and (known.body is not None or name not in _CABI_SYMBOLS):
            # A header py2bin ships is named `<math.h>` where a token of it
            # says where it came from.
            return (
                (known.token.origin or "") == "<math.h>"
                and known.result == DOUBLE
                and all(held == DOUBLE for held, _name in known.parameters)
            )
        if name in _MATH_BUILTINS:
            return True
        if name not in _CABI_SYMBOLS or _CABI_RESULTS.get(name) != "float":
            return False
        signature = _CABI_SYMBOLS[name][1]
        return bool(signature) and all(kind == "f64" for kind in signature)

    def math_overload(self, node: Call) -> "Value | None":
        """`std::sqrt(f)` of a float answers a float.

        <cmath> has each of these for a float and for a long double as well,
        chosen by what it is given. The answer of the double one, printed or
        measured, is another number.
        """

        if not self.cplusplus or not node.arguments:
            return None
        if self.lookup(node.name) is not None or not self.of_doubles(node.name):
            return None
        given = [self.type_unevaluated(one) for one in node.arguments]
        if not all(isinstance(one, FloatingType) for one in given):
            return None
        if all(one == FLOAT for one in given):
            answer = FLOAT
        elif any(one == LONG_DOUBLE for one in given):
            answer = LONG_DOUBLE
        else:
            return None
        self.width_settled = True
        value = self.call(node)
        if value.ctype != DOUBLE:
            return value
        if answer == LONG_DOUBLE:
            return Value(LONG_DOUBLE, value.expr)
        return Value(FLOAT, self.narrow(value.expr, FLOAT))

    def math_builtin(self, node: Call) -> Value:
        """Lower a one-instruction C math function.

        These are not library calls. Each maps to a single floating-point
        instruction the CPU already has, so the result is exact for the
        operations IEEE-754 defines exactly (sqrt is correctly rounded, and the
        rounding functions are exact), and nothing has to be linked.
        """

        if len(node.arguments) != 1:
            self.error(
                f"{node.name}() takes exactly one argument", node.token
            )
        value = self.rvalue(node.arguments[0])
        if not is_arithmetic(value.ctype):
            self.error(
                f"{node.name}() needs a number, not {value.ctype}", node.token
            )
        if node.name == "round" and not self.target.endswith("-arm64"):
            # x86-64's roundsd cannot break a tie away from zero, so the one
            # instruction is not round(). What it can do exactly is below.
            return Value(DOUBLE, self.round_away(self.widen(value)))
        return Value(DOUBLE, FloatUnary(_MATH_BUILTINS[node.name], self.widen(value)))

    def round_away(self, operand: FloatExpression) -> FloatExpression:
        """round(): to the nearest whole number, a tie going away from zero.

        Exact, not approximated: `trunc(x)` is exact, `x - trunc(x)` is exact
        (for any |x| that has a fraction at all, the two share every bit above
        it), and whether that is at least a half is a comparison. The step is
        one away from zero when it is, and nothing when it is not - written as
        arithmetic on 0 and 1, so there is no branch and no approximation.

        The classic shortcut, `floor(x + 0.5)`, is not this: the largest
        double below one half plus one half rounds up to 1.0, so it answers 1
        where round() answers 0. Negative zero survives - both a negative
        number that rounds to it and -0.0 itself - because the direction is
        the sign bit. A NaN compares false and comes back as itself; an
        infinity has a NaN for its fraction and so also comes back as itself.
        """

        x = self.materialize_float(operand)
        whole = self.materialize_float(FloatUnary("trunc", x))
        fraction = FloatUnary("abs", FloatBinary("sub", x, whole))
        step = IntToFloat(FloatCompare("ge", fraction, FloatConstant(0.5)))
        # The direction is read off the sign bit, not off `x < 0`: negative
        # zero is not less than zero, and asked that way its step came out
        # +0.0 - and -0.0 + +0.0 is +0.0, where round() keeps the sign. With
        # the bit, the step of a negative zero is -0.0 and the sum stays -0.0.
        negative = IntToFloat(
            IntBinary("urshift", FloatBits(x, 8), IntConstant(63))
        )
        away = FloatBinary(
            "sub",
            FloatConstant(1.0),
            FloatBinary("mul", FloatConstant(2.0), negative),
        )
        return FloatBinary("add", whole, FloatBinary("mul", step, away))

    def abs_overload(self, node: Call) -> "Value | None":
        """`std::abs` on a double, a float or a 64-bit integer.

        C has one `abs`, and it takes an int. C++ has one for every arithmetic
        type, declared by both <cmath> and <cstdlib>. By the time a call is
        compiled the `std::` is gone and py2bin's C <stdlib.h> is what answers
        to `abs` - so a double was converted to an int on the way in, and
        `std::abs(-0.5) > 0.01` was false. No diagnostic; a program comparing a
        scroll delta against a threshold ignored every small one.

        Only in C the C++ translator wrote, and only for py2bin's own `abs`: a
        program that defines one of its own gets its own, and plain C keeps
        C's answer, which is the int one.
        """

        if not self.cplusplus or len(node.arguments) != 1:
            return None
        if self.lookup("abs") is not None:
            return None
        declared = self.unit.functions.get("abs")
        if declared is not None and declared.token.origin != "<stdlib.h>":
            return None
        held = self.type_unevaluated(node.arguments[0])
        if isinstance(held, FloatingType):
            value = self.rvalue(node.arguments[0])
            magnitude = FloatUnary("abs", self.widen(value))
            return Value(held, self.narrow(magnitude, held))
        if isinstance(held, IntegerType) and held.size == 8 and held.signed:
            value = self.rvalue(node.arguments[0])
            x = self.materialize(self.fit(value.expr, held))
            # |x| as (x ^ m) - m, m being all ones for a negative x and none
            # otherwise: the shift is the arithmetic one.
            mask = IntBinary("rshift", x, IntConstant(63))
            return Value(held, IntBinary("sub", IntBinary("xor", x, mask), mask))
        return None

    def arena_builtin(self, node: Call) -> Value:
        """Reserve the arena and hand back its base.

        This is the only part of the heap the compiler has to provide: one
        anonymous mapping. `malloc` and its family are ordinary C written on
        top of it in <stdlib.h>, which is why they can be read rather than
        taken on trust.
        """

        if node.arguments:
            self.error("__py2bin_arena() takes no arguments", node.token)
        slot = self.take(8)
        self.emit(HeapInit(slot, ARENA_BYTES))
        return Value(PointerType(VOID), IntLoad(slot))

    def atomic_add_builtin(self, node: Call, swap: bool = False) -> Value:
        """`__py2bin_atomic_add(&word, n)` - add, and answer what was there.

        `__py2bin_atomic_swap(&word, v)` is the same shape and puts the value
        there instead of adding it. Two operations and no more: an add moves
        a bump pointer, and an exchange takes a lock. Everything else a
        program might want is refused, and says so.

        The one atomic py2bin emits, and the smallest one an allocator two
        threads share can be built on: a bump pointer moved with this hands
        two callers two different blocks, where a read and then a write hands
        them the same one.

        It is a builtin rather than `_Atomic` on a declaration because that
        keyword promises every operation on the type is atomic, and only this
        one is.
        """

        if len(node.arguments) != 2:
            self.error(
                f"__py2bin_atomic_{'swap' if swap else 'add'}(address, value) "
                f"takes two arguments",
                node.token,
            )
        address = self.rvalue(node.arguments[0])
        value = self.rvalue(node.arguments[1])
        if not isinstance(address.ctype, PointerType) and not is_integer(
            address.ctype
        ):
            self.error(
                "the first argument is the address of the word to add to",
                node.arguments[0].token,
            )
        if not is_integer(value.ctype):
            self.error(
                "the second argument is the amount to add",
                node.arguments[1].token,
            )
        slot = self.take(8)
        made = AtomicSwap if swap else AtomicAdd
        self.emit(
            made(
                slot, address.expr, self.fit(value.expr, LONG),
                self.atomic_width(address.ctype),
            )
        )
        return Value(LONG, IntLoad(slot))

    @staticmethod
    def atomic_width(ctype) -> int:
        """How many bytes an atomic operation through such a pointer touches."""

        reached = ctype.target if isinstance(ctype, PointerType) else None
        scalar = reached is not None and (
            is_integer(reached) or isinstance(reached, (FloatingType, PointerType))
        )
        held = size_of(reached) if scalar else 8
        return held if held in (1, 2, 4) else 8

    def atomic_compare_builtin(self, node: Call) -> Value:
        """`__py2bin_atomic_compare(&word, expected, v)` - what was there.

        `v` is written where that is `expected`, and nothing is where it is
        not.
        """

        if len(node.arguments) != 3:
            self.error(
                "__py2bin_atomic_compare(address, expected, value) takes "
                "three arguments",
                node.token,
            )
        address, expected, value = (self.rvalue(one) for one in node.arguments)
        if not isinstance(address.ctype, PointerType):
            self.error(
                "the first argument is the address of the word to compare",
                node.arguments[0].token,
            )
        for one, held in zip(node.arguments[1:], (expected, value)):
            if not is_integer(held.ctype):
                self.error("a word is compared with and given a number", one.token)
        slot = self.take(8)
        self.emit(
            AtomicCompare(
                slot, address.expr, self.fit(expected.expr, LONG),
                self.fit(value.expr, LONG), self.atomic_width(address.ctype),
            )
        )
        return Value(LONG, IntLoad(slot))

    def file_builtin(self, node: Call) -> Value:
        """One file syscall, with the kernel's own answer handed back.

        These are what <stdio.h>'s FILE layer and <filesystem> are written on
        top of, in C - the same arrangement as the allocator. A failure comes
        back as a negative errno rather than through anything hidden, because
        that is what the kernel returns and there is nowhere else to put it.

        POSIX only: the syscalls are the interface. Windows has handles and
        a different set of calls, and the headers reach those through the
        imports <windows.h> declares - which is why they are written with
        `#ifdef _WIN32` rather than pretending one shape fits both.
        """

        kind, arity = _FILE_BUILTINS[node.name]
        if self.target.startswith("windows-"):
            self.error(
                f"{node.name}() is a POSIX system call, and Windows has no "
                "such thing to make. py2bin's own headers use the functions "
                "<windows.h> imports there instead; code calling this "
                "directly needs the same `#ifdef _WIN32`",
                node.token,
            )
        if len(node.arguments) != arity:
            self.error(
                f"{node.name}() takes exactly {arity} argument(s)", node.token
            )
        arguments = []
        for argument in node.arguments:
            value = self.rvalue(argument)
            if not is_integer(value.ctype) and not isinstance(
                value.ctype, PointerType
            ):
                self.error(
                    f"{node.name}() takes integers and pointers, not "
                    f"{value.ctype}",
                    argument.token,
                )
            arguments.append(value.expr)
        slot = self.take(8)
        self.emit(FileCall(kind, slot, tuple(arguments)))
        return Value(LONG, IntLoad(slot))

    def jump_builtin(self, node: Call) -> Value:
        """``setjmp(env)`` and ``longjmp(env, value)``, which <setjmp.h> names.

        `setjmp` writes into the buffer where it is and what the registers a
        callee keeps hold, and answers 0; `longjmp` puts all of that back,
        and the `setjmp` answers again, this time with the value carried.

        The function a `setjmp` is in keeps none of its variables in a
        register. C leaves one that changed after the `setjmp` indeterminate
        unless it is `volatile`; kept in the frame, every one of them has the
        value it was last given, `volatile` or not.
        """

        context = self.functions[-1]
        setting = node.name == "__py2bin_setjmp"
        if len(node.arguments) != (1 if setting else 2):
            self.error(
                "setjmp() takes the jump buffer"
                if setting
                else "longjmp() takes the jump buffer and a value",
                node.token,
            )
        buffer = self.rvalue(node.arguments[0])
        if not isinstance(buffer.ctype, PointerType):
            self.error(
                f"a jump buffer is a `jmp_buf`, not {buffer.ctype}", node.token
            )
        if not setting:
            value = self.rvalue(node.arguments[1])
            if not is_integer(value.ctype):
                self.error("longjmp() carries an integer", node.token)
            carried = self.materialize(self.fit(value.expr, INT))
            self.emit(LongJump(self.materialize(buffer.expr), carried))
            return Value(INT, IntConstant(0))
        if not (context.call_body or context.is_main):
            self.error(
                f"setjmp() in {context.function.name}(), which target "
                f"{self.target!r} has no call for: every function is written "
                "into its caller there, and there is no frame to come back to",
                node.token,
            )
        self.sets_a_jump.add(context.function.name)
        slot = self.new_temp()
        self.emit(SetJump(self.materialize(buffer.expr), slot))
        return Value(INT, self.fit(IntLoad(slot), INT))

    def registers_at_exit(self) -> bool:
        """Whether this program calls `atexit` anywhere at all.

        Asked of the whole unit, since the call may be written below the
        `exit` that has to honour it. A program that never calls it leaves
        exactly as it did before there was anything to run.
        """

        if self.at_exit is None:
            found = False
            if "__py2bin_run_at_exit" in self.unit.functions:
                pending: "list[object]" = [
                    function.body
                    for function in self.unit.functions.values()
                    if function.body is not None
                ]
                seen: "set[int]" = set()
                while pending and not found:
                    node = pending.pop()
                    if isinstance(node, (list, tuple)):
                        pending.extend(node)
                        continue
                    if not dataclasses.is_dataclass(node) or id(node) in seen:
                        continue
                    seen.add(id(node))
                    if isinstance(node, Call) and node.name in (
                        "atexit", "__py2bin_atexit_with"
                    ):
                        found = True
                    for field in dataclasses.fields(node):
                        if field.name != "token":
                            pending.append(getattr(node, field.name))
            self.at_exit = found
        return self.at_exit

    def run_at_exit(self, token: Token) -> None:
        """Call what `atexit` was handed, where the program is leaving."""

        if self.registers_at_exit():
            self.discard(Call(token, "__py2bin_run_at_exit", []))

    def exit_builtin(self, node: Call) -> None:
        """`exit(status)` and `abort()`: stop the process, here and now.

        The IR already ends a program this way - it is what `return` from
        `main` compiles to - and nothing about it needs to be at the end of
        `main`, so a call anywhere works.
        """

        if node.name == "abort":
            if node.arguments:
                self.error("abort() takes no arguments", node.token)
            # 134 is what a shell reports for a process killed by SIGABRT.
            # py2bin cannot raise a signal, so this is the nearest thing that
            # a caller testing the status will recognise.
            self.emit(ExitValue(IntConstant(_ABORT_STATUS)))
            return
        if len(node.arguments) != 1:
            self.error(f"{node.name}() takes exactly one argument", node.token)
        value = self.rvalue(node.arguments[0])
        if not is_integer(value.ctype):
            self.error(f"{node.name}() needs an integer status", node.token)
        status = self.materialize(self.fit(value.expr, INT))
        if node.name == "exit":
            # `_Exit` leaves without them, which is what it is for.
            self.run_at_exit(node.token)
        self.emit(ExitValue(status))

    def argument_limit(self) -> int:
        """How many arguments this target can pass.

        ARM64 implements the AAPCS64 memory argument area, so it is bounded
        only by the frame; the x86 encoders still stop at their register
        count and reject the rest rather than truncating.
        """

        if self.target in _STACK_ARGUMENT_TARGETS:
            return _ARGUMENT_CEILING
        return _MAXIMUM_ARGUMENTS

    def vetted_prototype(self, function: "Function", node: Call) -> None:
        """Take a prototype for a symbol py2bin imports as the import itself.

        A prototype written the way a platform header writes one - `int
        WSAStartup(WORD, LPWSADATA);`, with no `extern` in front of it. The
        `extern` spelling has always become an import here; this one was a
        function declared and never defined, and the program was told to name
        a library for something that ships with the system. Checked against
        the same table, so a header that disagrees about what the function
        takes is refused by the disagreement.
        """

        declared = [held for held, _spelled in function.parameters]
        _symbol, signature = _CABI_SYMBOLS[node.name]
        if len(declared) != len(signature):
            self.error(
                f"prototype for {node.name!r} declares {len(declared)} "
                f"parameter(s) but its vetted adapter ABI takes "
                f"{len(signature)}",
                node.token,
            )
        for position, (held, kind) in enumerate(zip(declared, signature), 1):
            if not _matches_abi(held, kind):
                self.error(
                    f"parameter {position} of {node.name!r} is declared "
                    f"{str(held)!r} but its vetted adapter ABI passes "
                    f"{kind!r}",
                    node.token,
                )
        if not _matches_abi(
            function.result, _CABI_RESULTS[node.name], result=True
        ):
            self.error(
                f"prototype for {node.name!r} returns "
                f"{str(function.result)!r} but its vetted adapter ABI "
                f"returns {_CABI_RESULTS[node.name]!r}",
                node.token,
            )
        self.unit.externs[node.name] = function.result

    def copy_into(self, node: Call) -> Value:
        """`__py2bin_copy_into(&to, &from)`: build at the first a copy of the second.

        What the C++ translator writes wherever C++ makes a new object as a
        copy of another - a returned object, a thrown one, a member or a
        parameter built from what it was given. Not an assignment, because
        nothing has been built where the copy goes. A class that copies by
        code of its own is copied by its copy constructor; anything else by
        its bytes, which for those is the whole of what a copy is.
        """

        if len(node.arguments) != 2:
            self.error(f"{node.name}() takes two addresses", node.token)
        how = _BUILT_FROM_ANOTHER[node.name]
        moved = how != "copy" or self.taken(node.arguments[1]) or (
            self.returned_from_here(node)
        )
        destination = self.rvalue(node.arguments[0])
        source = self.rvalue(node.arguments[1])
        if not isinstance(destination.ctype, PointerType):
            self.error(
                f"{node.name}() builds an object where its first argument "
                f"points, and this is {destination.ctype}",
                node.token,
            )
        if not isinstance(destination.ctype.target, StructType):
            # A number, a pointer, an enumerator: its value is the whole of
            # a copy of one. Written by a container for whatever it holds,
            # which is as often an `int` as a class.
            if not isinstance(source.ctype, PointerType):
                self.error(
                    f"{node.name}() copies from where its second argument "
                    f"points, and this is {source.ctype}",
                    node.token,
                )
            target = destination.ctype.target
            if size_of(target) is None:
                self.error(f"{node.name}() cannot copy a {target}", node.token)
            address = self.materialize(destination.expr)
            value = self.load(source.ctype.target, self.materialize(source.expr))
            stored = self.assign_convert(value, target, node.token, "this copy")
            if is_floating(target):
                stored = self.materialize_float(stored)
            else:
                stored = self.materialize(stored)
            self.emit(
                HeapStore(address, self.stored_bits(stored, target), size_of(target))
            )
            return Value(VOID, IntConstant(0))
        held = destination.ctype.target
        if not (
            isinstance(source.ctype, PointerType)
            and isinstance(source.ctype.target, StructType)
            and (source.ctype.target is held or source.ctype.target == held)
        ):
            self.error(
                f"{node.name}() copies a {held} from what its second argument "
                f"points at, and this is {source.ctype}",
                node.token,
            )
        if (
            isinstance(node.arguments[1], Identifier)
            and node.arguments[1].name.startswith(_HANDED_BY_VALUE)
            and held.name in self.unit.moves
        ):
            return self.call(
                Call(node.token, self.unit.moves[held.name][3], node.arguments)
            )
        if how == "relocate" and held.name in self.unit.moves:
            moved = self.unit.moves[held.name][2]
        if not self.copied_by_code(
            held, destination.expr, source.expr, node.token,
            construct=how != "move over", taken=moved,
        ):
            self.copy_bytes(held, destination.expr, source.expr)
        return Value(VOID, IntConstant(0))

    def returned_from_here(self, node: Call) -> bool:
        """Whether this copy is of the function's own object, being returned.

        `return held;` where `held` is about to go out of scope: C++ moves
        it, asked to or not. And `throw held;` the same.
        """

        where, source = node.arguments
        if not (
            isinstance(where, Identifier)
            and where.name in ("__ret", _RAISED_OUT)
            and isinstance(source, Unary)
            and source.operator == "&"
            and isinstance(source.operand, Identifier)
        ):
            return False
        held = self.lookup(source.operand.name)
        return (
            held is not None
            and not held.static
            and not held.fixed
            and isinstance(held.ctype, StructType)
        )

    def default_into(self, node: Call) -> Value:
        """`__py2bin_default_into(&to)`: build an object where nothing was.

        Its bytes zeroed, which is what value-initialising one is for every
        type that has no constructor of its own, and then that constructor
        where it has one - the one the C++ translator named for the struct.
        What a container writes to fill a place it has made room for.
        """

        if len(node.arguments) != 1:
            self.error(f"{node.name}() takes one address", node.token)
        where = self.rvalue(node.arguments[0])
        if not isinstance(where.ctype, PointerType):
            self.error(
                f"{node.name}() builds an object where its argument points, "
                f"and this is {where.ctype}",
                node.token,
            )
        held = where.ctype.target
        size = size_of(held)
        if size is None:
            self.error(f"{node.name}() cannot build a {held}", node.token)
        address = self.materialize(where.expr)
        offset = 0
        while offset < size:
            unit = 8 if size - offset >= 8 else (
                4 if size - offset >= 4 else (2 if size - offset >= 2 else 1)
            )
            self.emit(
                HeapStore(
                    IntBinary("add", address, IntConstant(offset)),
                    IntConstant(0),
                    unit,
                )
            )
            offset += unit
        if isinstance(held, StructType) and held.name in self.unit.builds:
            named = self.unit.builds[held.name]
            function = self.unit.functions.get(named)
            if function is None or function.body is None:
                self.error(
                    f"struct {held.name} is built here, and its constructor "
                    f"{named}() is not defined in this translation unit",
                    node.token,
                )
            self.lower_callee(function)
            self.emit(Store(self.new_temp(), IRCall(named, (address,))))
        return Value(VOID, IntConstant(0))

    #: The printing calls, and where each one's format stands.
    _FORMATTED_AS_IT_RUNS = {
        "printf": ("__py2bin_printf_rt", 0),
        "fprintf": ("__py2bin_fprintf_rt", 1),
        "sprintf": ("__py2bin_sprintf_rt", 1),
        "snprintf": ("__py2bin_snprintf_rt", 2),
    }

    def formatted_as_it_runs(self, node: Call, answered: bool = False) -> Call:
        """`printf(fmt, ...)` where `fmt` is not a literal.

        A literal format is laid out here, at compile time, which is why the
        formatting costs what it does. A format held in a variable cannot be,
        and is not rare: a message table, a format chosen by a condition, a
        translated string. Those go to the formatter <stdio.h> carries, which
        reads the format as the program runs.

        So does a literal with something in it the laid-out form does not
        have - `%.*s`, `%#x`, `%.3d`, `%o`, `%p` - and one whose count of
        characters is wanted, which is what `answered` says.
        """

        entry = self._FORMATTED_AS_IT_RUNS.get(node.name)
        if entry is None or node.name in self.unit.functions:
            return node
        reader, at = entry
        if (
            node.name == "fprintf"
            and len(node.arguments) > 1
            and reader in self.unit.functions
            and "__py2bin_file_put" in self.unit.functions
            and not _a_standard_stream(node.arguments[0])
        ):
            # Any file at all, and which is known as the program runs.
            return Call(node.token, reader, list(node.arguments))
        if (
            len(node.arguments) <= at
            or reader not in self.unit.functions
            or (
                isinstance(node.arguments[at], StringLiteral)
                and not _read_as_it_runs(
                    node.arguments[at], len(node.arguments) - at - 1, answered
                )
            )
        ):
            return node
        return Call(node.token, reader, list(node.arguments))

    def call(self, node: Call) -> Value:
        node = self.formatted_as_it_runs(node, answered=node.name in ("printf", "fprintf"))
        narrower = self.math_of_another_width(node)
        if narrower is not None:
            return narrower
        if self.width_settled:
            self.width_settled = False
        else:
            chosen = self.math_overload(node)
            if chosen is not None:
                return chosen
        if self.unit.owning and self.already_in_place(node):
            return Value(VOID, IntConstant(0))
        if node.name in _BUILT_FROM_ANOTHER and node.name not in self.unit.functions:
            return self.copy_into(node)
        if node.name.startswith(_TAKEN) and len(node.arguments) == 1:
            return self.rvalue(node.arguments[0])
        if self.unit.owning or self.unit.taking:
            node = self.moving_call(node)
        if node.name in _BUILT_FROM_NOTHING and node.name not in self.unit.functions:
            return self.default_into(node)
        if node.name == "abs":
            overloaded = self.abs_overload(node)
            if overloaded is not None:
                return overloaded
        if (
            node.name == "__py2bin_round_away"
            and node.name not in self.unit.functions
        ):
            # What round() is on x86-64, by name, so that it can be run - and
            # checked against the one-instruction round() - on arm64 too.
            if len(node.arguments) != 1:
                self.error(f"{node.name}() takes exactly one argument", node.token)
            value = self.rvalue(node.arguments[0])
            if not is_arithmetic(value.ctype):
                self.error(f"{node.name}() needs a number, not {value.ctype}", node.token)
            return Value(DOUBLE, self.round_away(self.widen(value)))
        if node.name in _MATH_BUILTINS and self.lookup(node.name) is None:
            if node.name not in self.unit.functions:
                return self.math_builtin(node)
        if node.name == "__py2bin_arena" and node.name not in self.unit.functions:
            return self.arena_builtin(node)
        if (
            node.name == "__py2bin_atomic_add"
            and node.name not in self.unit.functions
        ):
            return self.atomic_add_builtin(node)
        if (
            node.name == "__py2bin_atomic_swap"
            and node.name not in self.unit.functions
        ):
            return self.atomic_add_builtin(node, swap=True)
        if (
            node.name == "__py2bin_atomic_compare"
            and node.name not in self.unit.functions
        ):
            return self.atomic_compare_builtin(node)
        if node.name in _FILE_BUILTINS and node.name not in self.unit.functions:
            return self.file_builtin(node)
        if (
            node.name in ("__py2bin_setjmp", "__py2bin_longjmp")
            and node.name not in self.unit.functions
        ):
            return self.jump_builtin(node)
        if node.name in _EXIT_BUILTINS and node.name not in self.unit.functions:
            self.exit_builtin(node)
            # `exit` does not come back, and C says its type is void. A caller
            # that uses the value of it is a caller that is wrong about what
            # it does, so there is nothing to hand back.
            return Value(INT, IntConstant(0))
        if node.name in _VARIADIC_BUILTINS and node.name not in self.unit.functions:
            return self.variadic_builtin(node)
        if node.name in _INTO_A_BUFFER and node.name not in self.unit.functions:
            return self.formatted_into(node, bounded=node.name in _BOUNDED_BUFFER)
        if node.name in ("printf", "fprintf") and node.name not in self.unit.functions:
            self.error(
                f"{node.name}'s return value is not implemented; call it as a "
                "statement, or use snprintf if the count is what is wanted",
                node.token,
            )
        held = self.lookup(node.name)
        if held is not None and not _can_be_called(held):
            # A local of that name which is not callable at all - `SOCKET
            # socket = socket(AF_INET, ...)`, where C++ said `::socket` and
            # meant the function. C++ has a spelling for that and C has none,
            # so the qualifier comes off in the stage above and the name
            # arrives here shadowed by something no call could mean. A
            # function of the same name is what was meant; a program where
            # this fires is one no C compiler would take either.
            if node.name in self.unit.functions or node.name in self.unit.externs:
                held = None
        if held is not None:
            # An object of function-pointer type shadows any function of the
            # same name, exactly as C's scoping says it does.
            return self.call_through(
                Identifier(node.token, node.name), node.arguments, node.token
            )
        if node.name in self.unit.externs:
            return self.extern_call(node, discarded=False)
        function = self.unit.functions.get(node.name)
        if function is None and node.name in _CABI_SYMBOLS:
            # The builtins above have already had their turn by here, so a
            # name that reaches this point is not one of them.
            # A symbol py2bin knows how to import, called with no declaration
            # anywhere in the unit. That happens where the header declaring
            # it was read by the C++ stage and its declarations dropped -
            # `gethostname` is one - and the table *is* the shape, so there
            # is nothing a prototype would have added: the call is checked
            # against the same signature either way. Written into the unit's
            # externs as well, which is what the import table downstream is
            # built from.
            self.unit.externs.setdefault(
                node.name, _CTYPE_OF_ABI.get(_CABI_RESULTS[node.name], INT)
            )
            return self.extern_call(node, discarded=False)
        if function is None:
            # `extern int (*handler)(int);` and then `handler(1)`: an object
            # another unit holds, called through. Nothing here can hold it.
            self.defined_nowhere(node.name, node.token)
            self.error(
                f"call to {node.name!r}, which is not a function declared in this "
                "translation unit or a declared extern",
                node.token,
            )
        if function.body is None and node.name in _CABI_SYMBOLS:
            self.vetted_prototype(function, node)
            return self.extern_call(node, discarded=False)
        if function.body is None:
            self.error(
                f"call to {node.name!r}, which is declared but never defined; "
                "py2bin has no linker, so the body of every function a program "
                "calls has to be in this translation unit - or, where it lives "
                "in a shared library somebody else shipped, name that library "
                f"with --library {_library_spelling(self.target)} and it "
                "becomes an import",
                node.token,
            )
        if function.name == "main":
            self.error(
                "py2bin's C compiler does not support calling main(): it is the "
                "process entry point, and its 'return' exits the process",
                node.token,
            )
        if self.unit.owning:
            function = self.built_in_place(function, node)
        if self.calls_are_real:
            return self.direct_call(function, node)
        return self.inline(function, node)

    # --- calls through a pointer -------------------------------------------
    #
    # The callee is not known until the program runs, so there is nothing to
    # inline and nothing to check at the call site beyond the POINTER's own
    # prototype -- which is precisely why C makes the prototype part of the
    # type. A target that is not a pointer to a function is rejected here.

    def call_through(
        self, target: Node, arguments: list[Node], token: Token
    ) -> Value:
        pointer = self.rvalue(target)
        ctype = pointer.ctype
        if not (
            isinstance(ctype, PointerType) and isinstance(ctype.target, FunctionType)
        ):
            self.error(
                f"this call needs a function or a pointer to one, not {ctype}",
                token,
            )
        signature = ctype.target
        if not self.calls_are_real:
            self.error(
                "a call through a function pointer needs a real machine call, "
                f"and the call ABI is not implemented for target {self.target!r}",
                token,
            )
        limit = self.argument_limit()
        # The same hidden argument a direct call to such a function gets: the
        # signature is what both sides agree on, so a pointer to a function
        # answering an aggregate is called exactly as its name would be.
        # A pointer declared `__stdcall` is called the way Windows calls, on
        # Windows: what is on the other side of it may be a DLL's method.
        platform = self.platform_convention(signature.convention)
        if platform and isinstance(signature.result, (FloatingType, StructType)):
            self.error(
                f"a call through {ctype}, declared __stdcall, answers "
                f"{signature.result}; Windows hands that back where a call "
                "py2bin makes through a pointer does not look for it. Not "
                "implemented",
                token,
            )
        answers = isinstance(signature.result, StructType)
        if len(signature.parameters) + (1 if answers else 0) > limit:
            self.error(
                f"{signature} takes {len(signature.parameters)} parameters; "
                f"py2bin's call ABI passes at most {limit} arguments "
                "in registers and does not implement stack arguments",
                token,
            )
        if len(arguments) != len(signature.parameters):
            self.error(
                f"a call through {ctype} takes {len(signature.parameters)} "
                f"argument(s), got {len(arguments)}",
                token,
            )
        # The pointer is evaluated first and pinned. Lowering an argument may
        # emit stores, and re-emitting the target expression after them would
        # both repeat any call inside it and let it read the wrong memory.
        address = self.materialize(pointer.expr)
        prepared = []
        for position, (argument, parameter) in enumerate(
            zip(arguments, signature.parameters), 1
        ):
            what = f"argument {position} of a call through {ctype}"
            if isinstance(parameter, StructType):
                if platform:
                    prepared.extend(
                        self.platform_aggregate(
                            argument, parameter, what, len(prepared)
                        )
                    )
                    continue
                prepared.append(self.aggregate_argument(argument, parameter, what))
                continue
            if platform and isinstance(parameter, FloatingType):
                self.error(
                    f"{what} is {parameter}, and the pointer is declared "
                    "__stdcall: Windows reads that from a floating-point "
                    "register, and a call py2bin makes through a pointer "
                    "passes it as its bits in an integer one, so the method "
                    "would read something else. Not implemented; hand it over "
                    "through a pointer",
                    argument.token,
                )
            bound = self.bound_reference(argument, parameter)
            if bound is not None:
                prepared.append(bound)
                continue
            unwrapped = self.header_scalar(argument, parameter)
            if unwrapped is not None:
                prepared.append(unwrapped)
                continue
            prepared.append(
                self.stored_bits(
                    self.assign_convert(
                        self.rvalue(argument), parameter, argument.token, what
                    ),
                    parameter,
                )
            )
        room = None
        if answers:
            room = self.take(signature.result.size)
            prepared.insert(0, SlotAddress(room))
        slot = self.new_temp()
        self.emit(Store(slot, IndirectCall(address, tuple(prepared))))
        if isinstance(signature.result, VoidType):
            return Value(VOID, IntConstant(0))
        if room is not None:
            return Value(signature.result, SlotAddress(room))
        return Value(
            signature.result, self.from_bits(IntLoad(slot), signature.result)
        )

    def extern_call(self, node: Call, *, discarded: bool) -> Value:
        name = node.name
        # The vetted table first, then whatever a named library claimed:
        # nothing a program says may replace a shape py2bin has checked.
        if name in _CABI_SYMBOLS:
            symbol, signature = _CABI_SYMBOLS[name]
            result_kind = _CABI_RESULTS[name]
        else:
            symbol, signature, result_kind = self.unit.library_symbols[name]
        if result_kind == "void" and not discarded:
            self.error(
                f"extern call {name}() returns void; its result is not a value and "
                "can only be discarded",
                node.token,
            )
        if len(node.arguments) != len(signature):
            self.error(
                f"{name}() takes {len(signature)} argument(s), got "
                f"{len(node.arguments)}",
                node.token,
            )
        arguments: list[IntExpression] = []
        for position, (argument, kind) in enumerate(
            zip(node.arguments, signature), 1
        ):
            what = f"argument {position} of {name}()"
            if kind in {"cstr", "cfmt", "cdata"}:
                if not isinstance(argument, StringLiteral):
                    self.error(
                        f"{what} must be a literal C string: py2bin materializes it "
                        "in the image, and a runtime pointer would need a lifetime "
                        "this compiler cannot verify",
                        argument.token,
                    )
                if kind != "cdata" and b"\0" in argument.data:
                    # A "cdata" callee is given the length separately, so it
                    # reads every byte rather than stopping at the first zero.
                    self.error(
                        f"{what} contains an embedded NUL the callee would truncate",
                        argument.token,
                    )
                if kind == "cfmt" and b"%" in argument.data:
                    self.error(
                        f"{name}() is variadic and py2bin passes no variadic "
                        "arguments, so its format string must not contain '%'",
                        argument.token,
                    )
                arguments.append(CStringConstant(argument.data + b"\0"))
                continue
            if kind == "ptr":
                # The prototype says what the pointer points at, which the
                # vetted table's kinds do not: `REFCLSID` is a pointer to a
                # GUID, and that is what makes a GUID handed to it a reference
                # C++ bound rather than a mistake.
                taken = self.unit.extern_parameters.get(name)
                if taken is None and name in self.unit.functions:
                    # A prototype written without `extern`, which is kept
                    # with the functions rather than with the externs.
                    taken = tuple(
                        held
                        for held, _spelled in self.unit.functions[name].parameters
                    )
                if taken is not None and position <= len(taken):
                    bound = self.bound_reference(argument, taken[position - 1])
                    if bound is not None:
                        arguments.append(bound)
                        continue
            value = self.rvalue(argument)
            if kind in ("ptr", "handle"):
                if value.null:
                    arguments.append(IntConstant(0))
                elif isinstance(value.ctype, PointerType):
                    arguments.append(value.expr)
                elif kind == "handle" and _matches_abi(value.ctype, kind):
                    # A socket, which the callee reads as a number. Passed as
                    # the whole word it is, without the narrowing an "int"
                    # would have written.
                    arguments.append(value.expr)
                else:
                    self.error(
                        f"{what} needs a pointer handle; pass a handle or NULL",
                        argument.token,
                    )
            elif kind == "f64":
                # A double travels in its own register class, so it is passed
                # as a double rather than squeezed through an integer.
                if not isinstance(value.ctype, (FloatingType, IntegerType)):
                    self.error(
                        f"{what} needs a number, not {value.ctype}", argument.token
                    )
                arguments.append(self.widen(value))
            else:
                if not is_integer(value.ctype):
                    self.error(
                        f"{what} needs an integer, not {value.ctype}", argument.token
                    )
                arguments.append(self.fit(value.expr, LLONG))
        # A double comes back in the floating register file, not as a word
        # in x0, and the node has to say so: the emitters choose the register
        # they read by the result kind, and a result read as a word was
        # whatever x0 held. The vetted table spells that "float" and a named
        # library's prototype "f64"; either is the same register.
        floating = result_kind in ("float", "f64")
        if name in _CABI_SYMBOLS:
            width = _CABI_RESULT_WIDTH.get(symbol, "i64")
        else:
            width = "f64" if floating else "i64"
        call = ExternCall(symbol, tuple(arguments), width)
        if discarded or result_kind == "void":
            if floating:
                self.emit(FloatStore(self.new_temp(), call))
            else:
                self.emit(Store(self.new_temp(), call))
            return Value(VOID, IntConstant(0))
        slot = self.new_temp()
        declared = self.unit.externs[name]
        if floating:
            self.emit(FloatStore(slot, call))
            return Value(declared, FloatLoad(slot))
        self.emit(Store(slot, call))
        return Value(declared, self.fit(IntLoad(slot), declared))

    def variadic_builtin(self, node: Call) -> Value:
        """`va_start`, `va_arg`, `va_end` and `va_copy`, written out here.

        A `va_list` is a pointer to the cells the call wrote its extra
        arguments into, so starting one is an assignment, reading one is a
        load and a step, and ending one is nothing at all.
        """

        if node.name == "va_end":
            return Value(VOID, IntConstant(0))
        if node.name in ("va_start", "va_copy"):
            if len(node.arguments) != 2:
                self.error(f"{node.name} takes two arguments", node.token)
            ctype, address = self.lvalue(node.arguments[0])
            if node.name == "va_copy":
                source = self.rvalue(node.arguments[1])
                self.emit(HeapStore(address, source.expr, 8))
                return Value(VOID, IntConstant(0))
            held = self.lookup(_VARIADIC_PARAMETER)
            if held is None:
                self.error(
                    "va_start is only meaningful inside a function whose "
                    "parameter list ends with '...'",
                    node.token,
                )
            self.emit(
                HeapStore(address, HeapLoad(self.address_of(held), 8), 8)
            )
            return Value(VOID, IntConstant(0))
        # `va_arg(ap, T)`: read the cell, then move past it.
        if len(node.arguments) != 2:
            self.error("va_arg takes a va_list and a type", node.token)
        wanted = node.arguments[1]
        if not isinstance(wanted, TypeArgument):
            self.error(
                "the second argument of va_arg has to be a type", node.token
            )
        ctype, address = self.lvalue(node.arguments[0])
        cell = self.new_temp()
        self.emit(Store(cell, HeapLoad(address, 8)))
        self.emit(
            HeapStore(address, _binary("add", IntLoad(cell), IntConstant(8)), 8)
        )
        held = wanted.ctype
        if is_floating(held):
            # Promoted to a double where it was passed, and rounded here if
            # the program asked for a float.
            return Value(
                held,
                self.assign_convert(
                    Value(DOUBLE, BitsFloat(HeapLoad(IntLoad(cell), 8), 8)),
                    held,
                    node.token,
                    "va_arg",
                ),
            )
        return Value(held, self.fit(HeapLoad(IntLoad(cell), 8), held))

    def gather_variadic(self, function: Function, node: Call) -> IntExpression:
        """Write the arguments past the named ones into a run of cells.

        C promotes what it passes to `...`: an integer narrower than `int`
        arrives as an `int`, and a `float` as a `double`. Each promoted value
        takes one eight-byte cell, so `va_arg` is a load and a step forward -
        which is the whole of what a `va_list` has to be here.
        """

        extra = node.arguments[len(function.parameters):]
        area = self.allocate(8 * max(1, len(extra)))
        for index, argument in enumerate(extra):
            value = self.rvalue(argument)
            if is_floating(value.ctype):
                self.emit(
                    HeapStore(
                        _binary("add", SlotAddress(area), IntConstant(index * 8)),
                        FloatBits(self.promote_float(value), 8),
                        8,
                    )
                )
                continue
            if not is_integer(value.ctype) and not isinstance(
                value.ctype, PointerType
            ):
                self.error(
                    f"a variadic argument has to be a number or a pointer, "
                    f"not {value.ctype}",
                    argument.token,
                )
            self.emit(
                HeapStore(
                    _binary("add", SlotAddress(area), IntConstant(index * 8)),
                    value.expr,
                    8,
                )
            )
        return SlotAddress(area)

    def promote_float(self, value: Value) -> FloatExpression:
        """A `float` argument arrives as a `double`, which C says it must."""

        return value.expr

    def prepare_arguments(
        self, function: Function, node: Call
    ) -> list[IntExpression]:
        """Check the argument count and convert each argument to its parameter.

        Every argument comes back as an INTEGER expression, because py2bin's
        internal call ABI passes a floating argument as the object's IEEE bit
        pattern in an integer register. That ABI is py2bin's own -- a compiled C
        function here is never called by anything but py2bin's own code -- and
        it means a double argument needs no new register class in either
        encoder while still delivering the exact value. Passing the bit pattern
        of the PARAMETER's type is what makes a 'float' parameter arrive as the
        four bytes its object holds.
        """

        if function.variadic:
            if len(node.arguments) < len(function.parameters):
                self.error(
                    f"{function.name}() takes at least "
                    f"{len(function.parameters)} argument(s), got "
                    f"{len(node.arguments)}",
                    node.token,
                )
        elif len(node.arguments) != len(function.parameters):
            self.error(
                f"{function.name}() takes {len(function.parameters)} argument(s), "
                f"got {len(node.arguments)}",
                node.token,
            )
        prepared: list[IntExpression] = []
        area: "IntExpression | None" = (
            self.gather_variadic(function, node) if function.variadic else None
        )
        for position, (argument, (parameter_type, name)) in enumerate(
            zip(node.arguments, function.parameters), 1
        ):
            what = f"argument {position} of {function.name}()"
            if isinstance(parameter_type, StructType):
                prepared.append(
                    self.aggregate_argument(argument, parameter_type, what)
                )
                continue
            bound = self.bound_reference(argument, parameter_type)
            if bound is not None:
                if self.handed_to_take(name, parameter_type, argument):
                    bound = IntBinary("add", bound, IntConstant(1))
                prepared.append(bound)
                continue
            unwrapped = self.header_scalar(argument, parameter_type)
            if unwrapped is not None:
                prepared.append(unwrapped)
                continue
            converted = self.assign_convert(
                self.rvalue(argument),
                parameter_type,
                argument.token,
                what,
            )
            if self.handed_to_take(name, parameter_type, argument):
                prepared.append(
                    IntBinary(
                        "add",
                        self.stored_bits(converted, parameter_type),
                        IntConstant(1),
                    )
                )
                continue
            prepared.append(self.stored_bits(converted, parameter_type))
        if area is not None:
            # One more argument than the program wrote: where the extras are.
            # It travels like any other, so the callee finds them whether it
            # was inlined into this frame or called into one of its own.
            prepared.append(area)
        return prepared

    def platform_convention(self, convention: "str | None") -> bool:
        """Whether a declared convention changes a call on this target.

        On Windows it does: the other side of a `__stdcall` pointer may be a
        DLL's method, or a function Windows calls back, and both follow the
        platform's rules rather than py2bin's. Anywhere else the word is
        ignored, as clang ignores it there, and nothing Windows compiled can
        be on the other side.
        """

        return convention is not None and self.target.startswith("windows-")

    def platform_difference(self, ctype: CType) -> "str | None":
        """How Windows passes this where py2bin's own calls do not, if it does.

        None where the two are one call: an integer or a pointer in its
        register, and an aggregate the platform passes by address as well -
        on x64 anything but 1, 2, 4 or 8 bytes, on ARM64 anything over 16.
        """

        if isinstance(ctype, FloatingType):
            return (
                f"Windows passes a {ctype} in a floating-point register, and "
                "py2bin reads one as its bits in an integer register"
            )
        if not isinstance(ctype, StructType):
            return None
        if self.target == "windows-x86_64":
            if ctype.size in (1, 2, 4, 8):
                return (
                    f"Windows passes {ctype}, {ctype.size} byte(s), as its bytes "
                    "in the register, and py2bin reads that register as its "
                    "address"
                )
            return None
        if _homogeneous_floating(ctype):
            return (
                f"Windows on ARM64 passes {ctype}, all floating members, in its "
                "floating-point registers"
            )
        if ctype.size <= 16:
            return (
                f"Windows on ARM64 passes {ctype}, {ctype.size} bytes, as its "
                "bytes in registers, and py2bin reads a register as its address"
            )
        return None

    def platform_aggregate(
        self, argument: Node, wanted: "StructType", what: str, used: int
    ) -> "list[IntExpression]":
        """A struct or union handed to what Windows compiled, as Windows takes it.

        py2bin's own calls pass the address and let the callee copy. A DLL's
        method was compiled to the platform's rule, and reads whatever is in
        the register as the value: on x64 an aggregate of 1, 2, 4 or 8 bytes
        is its bytes and anything else the address of a copy the callee may
        write to; on ARM64 up to 16 bytes is its bytes in one register or two,
        more is the address of a copy, and one made of floating members goes
        in the floating-point registers, which this does not write.
        """

        address = self.aggregate_argument(argument, wanted, what)
        size = wanted.size
        if self.target == "windows-x86_64":
            if size in (1, 2, 4, 8):
                return [HeapLoad(address, size, False)]
            return [self.platform_copy(wanted, address)]
        if _homogeneous_floating(wanted):
            self.error(
                f"{what} is {wanted}, all floating members, and Windows on "
                "ARM64 passes that in its floating-point registers, which a "
                "call py2bin makes through a pointer does not write. Not "
                "implemented; hand it over through a pointer",
                argument.token,
            )
        if size > 16:
            return [self.platform_copy(wanted, address)]
        if size in (1, 2, 4, 8):
            return [HeapLoad(address, size, False)]
        # Copied into whole words first, so no load reads a byte past the
        # object; what lands beyond its end is padding the callee never reads.
        room = SlotAddress(self.take(size))
        self.copy_bytes(wanted, room, address)
        if size < 8:
            return [HeapLoad(room, 8, False)]
        if used == 7:
            # Two words and one register left: the platform then puts the
            # whole object on the stack and nothing after it in a register,
            # which is not the order this passes arguments in.
            self.error(
                f"{what} is {wanted}, two words Windows on ARM64 wants in "
                "registers together, and only one argument register is left. "
                "Not implemented; hand it over through a pointer",
                argument.token,
            )
        return [
            HeapLoad(room, 8, False),
            HeapLoad(IntBinary("add", room, IntConstant(8)), 8, False),
        ]

    def platform_copy(
        self, wanted: "StructType", address: IntExpression
    ) -> IntExpression:
        """The address of a copy made for the callee, which the callee owns."""

        room = SlotAddress(self.take(wanted.size))
        self.copy_bytes(wanted, room, address)
        return room

    def check_platform_callee(self, function: Function) -> None:
        """Refuse a function Windows may call with values py2bin does not read.

        Declared `__stdcall`, a function is one a Windows header says code
        compiled elsewhere calls: a callback, or a method of an interface
        handed to a DLL. py2bin reads every parameter from an integer register
        and an aggregate as an address, so a double, or a struct small enough
        to travel as its bytes, would be read as something else and the
        function would run on it without a word.
        """

        for position, (parameter_type, _name) in enumerate(function.parameters, 1):
            reason = self.platform_difference(parameter_type)
            if reason is not None:
                self.error(
                    f"{function.name}() is declared __stdcall, so Windows may call "
                    f"it, and its parameter {position} is {parameter_type}: "
                    f"{reason}. Receiving it that way is not implemented; take "
                    "a pointer to it instead",
                    function.token,
                )
        if isinstance(function.result, (FloatingType, StructType)):
            self.error(
                f"{function.name}() is declared __stdcall, so Windows may call "
                f"it, and it answers {function.result}, which Windows looks for "
                "somewhere py2bin does not put it. Not implemented",
                function.token,
            )

    def check_convention_kept(
        self, given: CType, wanted: CType, token: Token, what: str
    ) -> None:
        """Refuse to make a function of one convention a pointer of the other
        where the two would be called differently.

        A `__stdcall` pointer is called the way Windows calls, and a function
        py2bin compiled without the word reads what py2bin passes. Where every
        parameter is an integer or a pointer that is one call; where one is
        not, the pointer holds a function one of the two calls hands something
        it does not read.
        """

        if not (
            isinstance(given, PointerType)
            and isinstance(given.target, FunctionType)
            and isinstance(wanted, PointerType)
            and isinstance(wanted.target, FunctionType)
        ):
            return
        before, after = given.target.convention, wanted.target.convention
        if before == after or not self.platform_convention(before or after):
            return
        signature = wanted.target
        reason = None
        for held in signature.parameters:
            reason = self.platform_difference(held)
            if reason is not None:
                break
        if reason is None:
            if not isinstance(signature.result, (FloatingType, StructType)):
                return
            reason = f"it answers {signature.result}, which the two hand back differently"
        if after is not None:
            turned = (
                f"{given}, which is not declared __stdcall, into {wanted}, "
                "which is"
            )
        else:
            turned = (
                f"{given}, which is declared __stdcall, into {wanted}, which "
                "is not"
            )
        self.error(
            f"{what} makes {turned}: {reason}. A call made one way would hand "
            "the function something it reads the other way; hand the value "
            "over through a pointer instead",
            token,
        )

    def aggregate_argument(
        self, argument: Node, wanted: "StructType", what: str
    ) -> IntExpression:
        """A struct or union handed over by value: the address of the object.

        py2bin links nothing it did not compile, so what a call looks like on
        the wire is py2bin's own choice rather than the platform's. An
        aggregate is bigger than the one word a parameter travels in, so what
        travels is where it lives and the callee makes the copy on entry -
        which is where C's promise that the callee has its own object is kept.
        Copying here as well would be a second copy nobody reads.
        """

        value = self.rvalue(argument)
        if not isinstance(value.ctype, StructType) or value.ctype is not wanted:
            self.error(
                f"{what} needs {wanted}, but this is {value.ctype}", argument.token
            )
        # Pinned, because the address is written into the call and everything
        # downstream may read that expression again: an argument reached
        # through a call of its own would otherwise make the call twice.
        return self.materialize(value.expr)

    # --- real calls --------------------------------------------------------
    #
    # On a target whose encoder implements the call ABI, a call is a call: the
    # callee is lowered once into its own IR Function with its own frame, and
    # the call site branches to it. Recursion then costs nothing special -- the
    # body being lowered simply refers to itself by name.

    def direct_call(self, function: Function, node: Call) -> Value:
        limit = self.argument_limit()
        # A function answering an aggregate is given one argument more than it
        # was written with: the room to write the answer into.
        answers = isinstance(function.result, StructType)
        if len(function.parameters) + (1 if answers else 0) > limit:
            self.error(
                f"{function.name}() takes {len(function.parameters)} parameters; "
                f"py2bin's call ABI passes at most {limit} arguments "
                "in registers and does not implement stack arguments",
                node.token,
            )
        prepared = self.prepare_arguments(function, node)
        room = None
        if answers:
            # The caller's room, not the callee's: what the callee holds ends
            # with its frame, and the value has to outlive the call.
            room = self.take(function.result.size)
            prepared.insert(0, SlotAddress(room))
        self.lower_callee(function)
        call = IRCall(function.name, tuple(prepared))
        # Pin the result in a slot at once. Everything downstream may re-read a
        # value any number of times, and re-emitting a call expression would
        # make the call happen again -- the defect this backend has produced
        # more often than any other.
        slot = self.new_temp()
        self.emit(Store(slot, call))
        if isinstance(function.result, VoidType):
            return Value(VOID, IntConstant(0))
        if room is not None:
            # An aggregate is carried as the address of the object, and the
            # callee has already written it there.
            return Value(function.result, SlotAddress(room))
        # A floating result came back as its bit pattern in the integer result
        # register, the mirror image of how prepare_arguments passed one in.
        return Value(function.result, self.from_bits(IntLoad(slot), function.result))

    def declare_parameters(
        self, function: Function
    ) -> "list[tuple[Local, str, StructType]]":
        """One slot per parameter, and the aggregates still to be copied.

        A parameter travels in one word. An aggregate does not fit in one, so
        its slot holds the address the caller handed over and the name the
        program wrote is given to a local of its own - which is where the copy
        goes, once every parameter has the slot the ABI put it in.
        """

        copied: "list[tuple[Local, str, StructType]]" = []
        for parameter_type, name in function.parameters:
            if isinstance(parameter_type, StructType):
                passed = self.declare(
                    _by_value_parameter(name),
                    PointerType(parameter_type),
                    function.token,
                )
                copied.append((passed, name, parameter_type))
            else:
                passed = self.declare(name, parameter_type, function.token)
            if passed.slot != self.stack_slots - 1:
                raise AssertionError("a parameter must occupy exactly one stack slot")
        return copied

    def align_up(self, local: Local, ctype: CType, aligned: int) -> None:
        """Put a local at a multiple of ``aligned``.

        A slot is at a multiple of eight. Room for the rest of the way to the
        next multiple of this, and its address held.
        """

        room = self.allocate((size_of(ctype) or 1) + aligned - 8)
        self.emit(Store(local.slot, _binary(
            "and",
            _binary("add", SlotAddress(room), IntConstant(aligned - 1)),
            IntConstant(-aligned),
        )))
        local.indirect = True

    def copy_aggregates_in(
        self, function: Function, copied: "list[tuple[Local, str, StructType]]"
    ) -> None:
        """The copy C promises the callee its own aggregate parameter is.

        After every parameter slot is settled, because these locals are not
        parameters: they live wherever the frame has room, and the body writes
        to them exactly as it would to any object of its own.
        """

        for passed, name, parameter_type in copied:
            local = self.declare(name, parameter_type, function.token)
            if align_of(parameter_type) > 8:
                self.align_up(local, parameter_type, align_of(parameter_type))
            if self.copied_by_code(
                parameter_type,
                self.address_of(local),
                self.load(passed.ctype, SlotAddress(passed.slot)).expr,
                function.token,
                construct=True,
            ):
                continue
            self.copy_bytes(
                parameter_type,
                self.address_of(local),
                self.load(passed.ctype, SlotAddress(passed.slot)).expr,
            )

    def lower_callee(self, function: Function) -> None:
        """Lower ``function`` into its own IR body, once.

        A call that arrives while the callee's own body is still being lowered
        is exactly what recursion is; the name is already reserved, so it just
        returns and the call site emits its branch.
        """

        if function.name in self.lowered or function.name in self.lowering:
            return
        assert function.body is not None
        if self.platform_convention(function.convention):
            self.check_platform_callee(function)
        self.lowering.add(function.name)
        saved = (
            self.operations,
            self.stack_slots,
            self.peak_slots,
            self.reserved_slots,
            self.scopes,
            self.buffer_slot,
            self.digit_slot,
            self.text_slot,
            self.float_scratch,
            self.float_entry,
            self.float_dispatch,
            self.float_returns,
            self.float_writers,
            self.break_targets,
            self.continue_targets,
            self.switches,
            self.functions,
        )
        self.operations = []
        self.stack_slots = 0
        self.peak_slots = 0
        self.reserved_slots = 0
        self.scopes = [{}]
        self.buffer_slot = None
        self.digit_slot = None
        self.text_slot = None
        self.float_scratch = {}
        self.float_entry = None
        self.float_dispatch = None
        self.float_returns = []
        self.float_writers = {}
        self.break_targets = []
        self.continue_targets = []
        self.switches = []
        self.functions = []
        try:
            answers = isinstance(function.result, StructType)
            if answers:
                # Ahead of everything the program wrote, because the call site
                # writes it there: the room the answer is copied into.
                self.declare(
                    _RESULT_POINTER, PointerType(function.result), function.token
                )
            copied = self.declare_parameters(function)
            if function.variadic:
                self.declare(_VARIADIC_PARAMETER, PointerType(CHAR), function.token)
            wanted = (
                (1 if answers else 0)
                + len(function.parameters)
                + (1 if function.variadic else 0)
            )
            if self.stack_slots != wanted:
                raise AssertionError("parameter slots must be slots 0..n-1")
            self.note_what_is_in_place(function)
            self.copy_aggregates_in(function, copied)
            context = FunctionContext(
                function,
                None,
                self.new_label(f"return_{function.name}"),
                False,
                call_body=True,
                entry=len(self.operations),
            )
            for parameter_type, _name in function.parameters:
                # `int a[n][m]`: m is read on the way in, once.
                self.settle_lengths(parameter_type, function.token)
            self.functions.append(context)
            self.block(function.body)
            self.functions.pop()
            self.clear_sites(context)
            self.check_labels(context)
            # Falling off the end of a non-void function is undefined in C.
            # Returning a defined 0 is the one choice that cannot surprise:
            # nothing is left to run off the end of the body into.
            self.emit(
                IRReturn(
                    None
                    if isinstance(function.result, (VoidType, StructType))
                    else IntConstant(0)
                )
            )
            # After the return, so nothing can fall into it.
            self.emit_float_dispatch()
            body = IRFunction(
                function.name,
                wanted,
                self.peak_slots,
                self.operations,
                register_homes=function.name not in self.sets_a_jump,
            )
        finally:
            (
                self.operations,
                self.stack_slots,
                self.peak_slots,
                self.reserved_slots,
                self.scopes,
                self.buffer_slot,
                self.digit_slot,
                self.text_slot,
                self.float_scratch,
                self.float_entry,
                self.float_dispatch,
                self.float_returns,
                self.float_writers,
                self.break_targets,
                self.continue_targets,
                self.switches,
                self.functions,
            ) = saved
            self.lowering.discard(function.name)
        self.lowered[function.name] = body

    def inline(self, function: Function, node: Call) -> Value:
        if function.name in self.active:
            self.error(
                f"recursive call to {function.name}(): py2bin's call ABI is not "
                f"implemented for target {self.target!r}, so every function is "
                "inlined there and recursion cannot be expressed; the targets "
                f"that do support it are {', '.join(sorted(CALL_CAPABLE_TARGETS))}",
                node.token,
            )
        prepared = self.prepare_arguments(function, node)
        self.scopes.append({})
        wanted = [*function.parameters]
        if function.variadic:
            wanted.append((PointerType(CHAR), _VARIADIC_PARAMETER))
        for (parameter_type, name), expression in zip(wanted, prepared):
            local = self.declare(name, parameter_type, node.token)
            if isinstance(parameter_type, StructType):
                # What arrived is the address of the caller's object; the copy
                # C promises is made here, exactly as a real call makes it on
                # entry to its own frame.
                if self.copied_by_code(
                    parameter_type,
                    SlotAddress(local.slot),
                    expression,
                    node.token,
                    construct=True,
                ):
                    continue
                self.copy_bytes(
                    parameter_type, SlotAddress(local.slot), expression
                )
                continue
            self.emit(
                HeapStore(
                    SlotAddress(local.slot), expression, size_of(parameter_type)
                )
            )
        self.note_what_is_in_place(function)
        room = None
        if isinstance(function.result, StructType):
            # The room for the answer belongs to this frame either way when
            # the body is spliced into it; the hidden name is what 'return'
            # finds, so the two paths write the answer the same way.
            room = self.take(function.result.size)
            held = self.declare(
                _RESULT_POINTER, PointerType(function.result), node.token
            )
            self.emit(HeapStore(SlotAddress(held.slot), SlotAddress(room), 8))
        result_slot = None
        if not isinstance(function.result, (VoidType, StructType)):
            result_slot = self.new_temp()
            self.emit(Store(result_slot, IntConstant(0)))
        return_label = self.new_label(f"return_{function.name}")
        context = FunctionContext(function, result_slot, return_label, False)
        for parameter_type, _name in function.parameters:
            self.settle_lengths(parameter_type, node.token)
        self.functions.append(context)
        self.active.append(function.name)
        saved_breaks, self.break_targets = self.break_targets, []
        saved_continues, self.continue_targets = self.continue_targets, []
        saved_switches, self.switches = self.switches, []
        self.block(function.body)
        self.break_targets = saved_breaks
        self.continue_targets = saved_continues
        self.switches = saved_switches
        self.active.pop()
        self.functions.pop()
        self.check_labels(context)
        self.emit(Label(return_label))
        self.scopes.pop()
        if room is not None:
            return Value(function.result, SlotAddress(room))
        if result_slot is None:
            return Value(VOID, IntConstant(0))
        return Value(function.result, self.from_bits(IntLoad(result_slot), function.result))

    def check_labels(self, context: FunctionContext) -> None:
        for name, token in context.pending:
            if name not in context.defined:
                self.error(
                    f"goto {name}: there is no label {name!r} in "
                    f"{context.function.name}()",
                    token,
                )

    # --- statements ---

    def block(self, node: Compound) -> None:
        self.scopes.append({})
        for statement in node.body:
            self.statement(statement)
        self.scopes.pop()

    def statement(self, node: Node) -> None:
        """One statement, then its temporaries handed back.

        Every intermediate a statement needs is dead once it finishes: C gives
        no way to name a temporary, so nothing outside can still be holding
        one. Slots were previously taken and never given back, which made the
        frame grow with the *length* of a function rather than with how much
        it needs at once - about eighteen hundred statements reached the
        512 KB limit and the build was refused.

        The mark is taken here, per statement, which is what makes this safe
        around loops. A `while` evaluates its condition into temporaries taken
        before the body is lowered, and the body's own statements can only
        reclaim down to marks above those - so the condition's slots survive
        the body, which at run time they must, since the loop comes back to
        them. The whole `while` is itself one statement in its enclosing list,
        so its condition is reclaimed once the loop is done.
        """

        mark = self.stack_slots
        self.statement_body(node)
        self.release_temporaries(mark)

    def statement_body(self, node: Node) -> None:
        if isinstance(node, Compound):
            self.block(node)
            return
        if isinstance(node, ExpressionStatement):
            if node.expression is not None:
                self.expression_statement(node.expression)
            return
        if isinstance(node, Declaration):
            self.declaration(node)
            return
        if isinstance(node, If):
            self.if_statement(node)
            return
        if isinstance(node, While):
            self.while_statement(node)
            return
        if isinstance(node, DoWhile):
            self.do_while_statement(node)
            return
        if isinstance(node, For):
            self.for_statement(node)
            return
        if isinstance(node, Switch):
            self.switch_statement(node)
            return
        if isinstance(node, Labeled):
            self.labeled_statement(node)
            return
        if isinstance(node, Goto):
            context = self.functions[-1]
            target = context.labels.setdefault(
                node.name, self.new_label(f"goto_{node.name}")
            )
            context.pending.append((node.name, node.token))
            self.emit(Jump(target))
            return
        if isinstance(node, Break):
            if not self.break_targets:
                self.error("'break' is not inside a loop or switch", node.token)
            self.emit(Jump(self.break_targets[-1]))
            return
        if isinstance(node, Continue):
            if not self.continue_targets:
                self.error("'continue' is not inside a loop", node.token)
            self.emit(Jump(self.continue_targets[-1]))
            return
        if isinstance(node, Return):
            self.return_statement(node)
            return
        self.error("unsupported statement", node.token)

    def expression_statement(self, node: Node) -> None:
        """A full expression evaluated for its effect, with its value discarded."""

        if isinstance(node, Call):
            node = self.formatted_as_it_runs(node)
            if node.name == "printf" and "printf" not in self.unit.functions:
                self.printf(node)
                return
            if node.name == "fprintf" and "fprintf" not in self.unit.functions:
                self.fprintf(node)
                return
            if node.name in _INTO_A_BUFFER and node.name not in self.unit.functions:
                self.formatted_into(node, bounded=node.name in _BOUNDED_BUFFER)
                return
            if node.name in _VARIADIC_BUILTINS and node.name not in self.unit.functions:
                self.variadic_builtin(node)
                return
            if node.name in self.unit.externs:
                self.extern_call(node, discarded=True)
                return
            # The same, for one whose answer is thrown away: a vetted symbol
            # called where nothing declared it. Not one this compiler
            # implements itself, though - `exit` is in the table *and* is a
            # builtin that ends the program, and taken as an import here it
            # never reached the builtin below: a program that called it
            # emitted no stop at all.
            if (
                node.name in _CABI_SYMBOLS
                and node.name not in self.unit.functions
                and node.name not in _EXIT_BUILTINS
                and node.name not in _FILE_BUILTINS
                and node.name not in _INTO_A_BUFFER
                and node.name not in _VARIADIC_BUILTINS
            ):
                self.unit.externs.setdefault(
                    node.name,
                    _CTYPE_OF_ABI.get(_CABI_RESULTS[node.name], INT),
                )
                self.extern_call(node, discarded=True)
                return
            # And one a header *did* write a prototype for, called where its
            # answer is thrown away. Read as a value instead, a symbol whose
            # prototype says `void` - `freeaddrinfo(addresses);` - was
            # refused for having no value to give, which is exactly what the
            # statement was not asking for.
            prototyped = self.unit.functions.get(node.name)
            if (
                prototyped is not None
                and prototyped.body is None
                and node.name in _CABI_SYMBOLS
            ):
                self.vetted_prototype(prototyped, node)
                self.extern_call(node, discarded=True)
                return
        if isinstance(node, Comma):
            self.expression_statement(node.left)
            self.expression_statement(node.right)
            return
        self.rvalue(node)

    def stored_declaration(self, node: Declaration) -> None:
        """`static int n = 0;` inside a block: one object, named only here.

        The slot is keyed by the declaration itself rather than by the call,
        which is what makes this survive inlining: a body compiled into three
        call sites is the same `Declaration` node three times, so all three
        name the one object C promises - and not one object per inlining,
        which is why this used to be refused outright.

        The initial value has to be a constant, as C requires: it is written
        into the static block rather than stored on the way past, so a
        declaration reached twice does not initialise twice.
        """

        for ctype, name, initializer in node.entries:
            if isinstance(ctype, VoidType):
                self.error(f"{name!r} cannot have type void", node.token)
            if isinstance(ctype, ArrayType) and ctype.count is None:
                ctype = self.deduce_array(ctype, initializer, node.token)
            local = self.stored_locals.get((id(node), name))
            if local is None:
                # Reached without having been seen by the pass that gives
                # these their storage, which walks every function's body.
                self.error(
                    f"{name!r} is a static object in a body py2bin did not "
                    f"read before it started compiling",
                    node.token,
                )
            self.scopes[-1][name] = local

    # --- arrays whose length varies ----------------------------------------
    #
    # `int v[n];` takes its room from the stack when the declaration is
    # reached. The frame's own slots are reached from the frame pointer, so
    # the stack pointer is free to move below them, and a function's return
    # takes it back from the frame pointer whatever was taken.
    #
    # What a declaration reached again has to give back is the question. C
    # ends the life of such an array when control leaves its scope, which a
    # `break`, a `continue` or a `goto` does without passing any one place.
    # So nothing is given back on the way out; it is given back on the way
    # back in. A declaration remembers where the stack pointer was when it
    # last took its room, and reached again it starts from there: whatever
    # was taken since belonged to that turn of its scope, or to a scope
    # entered after it, and all of that is over. The one case where the
    # remembered place is stale is when a declaration around it - earlier in
    # an enclosing scope - has run again in between and moved everything; so
    # each declaration counts its runs, and a remembered place is used only
    # while the counts of the declarations around it are what they were.

    def length_of(self, ctype: "VariableArrayType", token: Token) -> IntExpression:
        """How many elements an array type has, as a value."""

        if isinstance(ctype.length, int):
            return IntConstant(ctype.length)
        noted = self.lengths.get(id(ctype))
        if noted is not None and noted[0] is ctype:
            return IntLoad(noted[1])
        # A type that names no object - `sizeof(int[n])`, a cast - has its
        # length worked out where it is written.
        value = self.rvalue(ctype.length)  # type: ignore[arg-type]
        if not is_integer(value.ctype):
            self.error("the length of an array is an integer", token)
        return self.materialize(self.fit(value.expr, LLONG))

    def size_as_it_runs(self, ctype: CType, token: Token) -> IntExpression:
        """The size of a type in bytes, as a value."""

        if isinstance(ctype, VariableArrayType):
            return _binary(
                "mul",
                self.length_of(ctype, token),
                self.size_as_it_runs(ctype.element, token),
            )
        size = size_of(ctype)
        if size is None:
            self.error(f"{ctype} is an incomplete type, and has no size", token)
        return IntConstant(size)

    def settle_lengths(self, ctype: CType, token: Token) -> None:
        """Work out every length a declared type writes, now, and keep it.

        C evaluates the bound when the declaration is reached and the type
        keeps that value whatever happens to the variables in it afterwards,
        so each is put in a slot of its own.
        """

        while isinstance(ctype, (PointerType, ArrayType)):
            if isinstance(ctype, VariableArrayType) and not isinstance(
                ctype.length, int
            ):
                value = self.rvalue(ctype.length)  # type: ignore[arg-type]
                if not is_integer(value.ctype):
                    self.error("the length of an array is an integer", token)
                slot = self.allocate(8)
                self.emit(Store(slot, self.fit(value.expr, LLONG)))
                self.lengths[id(ctype)] = (ctype, slot)
            ctype = ctype.target if isinstance(ctype, PointerType) else ctype.element

    def declare_variable_array(
        self, name: str, ctype: CType, initializer: object, token: Token
    ) -> None:
        """``int v[n];``: take the room from the stack, and name it."""

        context = self.functions[-1]
        if not (context.call_body or context.is_main):
            self.error(
                f"{name!r} is an array whose length varies, in a function "
                f"target {self.target!r} has no call for: every function is "
                "written into its caller there, and has no frame of its own "
                "to take the room from",
                token,
            )
        if initializer is not None:
            self.error(
                f"{name!r} is an array whose length varies, and C gives such "
                "an array no initializer (C11 6.7.9p3)",
                token,
            )
        scope = self.scopes[-1]
        if name in scope:
            self.error(f"{name!r} is already declared in this scope", token)
        self.settle_lengths(ctype, token)
        local = Local(ctype, self.allocate(8), indirect=True)
        around = [
            site.count
            for site in context.sites
            if any(site.scope is open_scope for open_scope in self.scopes)
        ]
        # Above every slot this function has used so far, not merely those
        # in use: these three are cleared where the function starts, and a
        # slot an earlier statement borrowed for its own working would be
        # written by that statement after the clearing.
        self.stack_slots = max(self.stack_slots, self.peak_slots)
        site = _VariableSite(
            scope, self.allocate(8), self.allocate(8), self.allocate(8)
        )
        context.sites.append(site)
        total: IntExpression = IntConstant(0)
        for count in around:
            total = _binary("add", total, IntLoad(count))
        fresh = self.new_label("room_fresh")
        ready = self.new_label("room_ready")
        self.emit(JumpIfFalse(IntLoad(site.saved), fresh))
        self.emit(
            JumpIfFalse(IntCompare("eq", IntLoad(site.marked), total), fresh)
        )
        self.emit(SetStackPointer(IntLoad(site.saved)))
        self.emit(Jump(ready))
        self.emit(Label(fresh))
        self.emit(Store(site.saved, StackPointer()))
        self.emit(Store(site.marked, total))
        self.emit(Label(ready))
        self.emit(
            Store(site.count, _binary("add", IntLoad(site.count), IntConstant(1)))
        )
        # Rounded up to sixteen bytes, so the stack pointer keeps whatever
        # alignment it had.
        wanted = _binary(
            "and",
            _binary("add", self.size_as_it_runs(ctype, token), IntConstant(15)),
            IntConstant(-16),
        )
        self.emit(
            Store(local.slot, _binary("sub", IntLoad(site.saved), wanted))
        )
        if self.target.startswith("windows-"):
            # Windows grows a stack one page at a time, by a guard page
            # below what is in use: room taken past it has to be touched a
            # page at a time on the way down, or the first use of the far
            # end faults where nothing is mapped.
            page = self.allocate(8)
            again = self.new_label("room_page")
            reached = self.new_label("room_reached")
            self.emit(Store(page, IntLoad(site.saved)))
            self.emit(Label(again))
            self.emit(
                JumpIfFalse(
                    IntCompare(
                        "ge",
                        _binary("sub", IntLoad(page), IntConstant(4096)),
                        IntLoad(local.slot),
                    ),
                    reached,
                )
            )
            self.emit(Store(page, _binary("sub", IntLoad(page), IntConstant(4096))))
            self.emit(HeapStore(IntLoad(page), IntConstant(0), 8))
            self.emit(Jump(again))
            self.emit(Label(reached))
        self.emit(SetStackPointer(IntLoad(local.slot)))
        scope[name] = local

    def clear_sites(self, context: FunctionContext) -> None:
        """Start a function with no room remembered and nothing counted."""

        if not context.sites:
            return
        cleared = [
            Store(slot, IntConstant(0))
            for site in context.sites
            for slot in (site.saved, site.count, site.marked)
        ]
        self.operations[context.entry : context.entry] = cleared

    def declaration(self, node: Declaration) -> None:
        if node.stored:
            self.stored_declaration(node)
            return
        for ctype, name, initializer in node.entries:
            if isinstance(ctype, VoidType):
                self.error(f"{name!r} cannot have type void", node.token)
            if (
                isinstance(ctype, FunctionType)
                and initializer is None
                and self.lookup(name) is None
                and (name in self.unit.functions or name in self.unit.externs)
            ):
                # `int later(int);` inside a block names the function of the
                # file, which this unit has: nothing is declared here that
                # was not already.
                continue
            if (
                isinstance(ctype, ArrayType)
                and isinstance(initializer, tuple)
                and len(initializer[1]) == 1
                and isinstance(initializer[1][0], StringLiteral)
                and is_integer(ctype.element)
            ):
                # `char s[] = { "text" };` - C lets a string that fills an
                # array wear braces, and it means what it means without.
                initializer = initializer[1][0]
            if varies(ctype):
                self.declare_variable_array(name, ctype, initializer, node.token)
                continue
            self.settle_lengths(ctype, node.token)
            if isinstance(ctype, ArrayType) and ctype.count is None:
                ctype = self.deduce_array(ctype, initializer, node.token)
            if initializer is None and isinstance(ctype, StructType):
                passed = self.lookup(_HANDED_BY_VALUE + name)
                if passed is not None and passed.in_place and name not in self.scopes[-1]:
                    # The parameter itself, at the address handed over.
                    self.scopes[-1][name] = Local(
                        ctype, passed.slot, indirect=True, in_place=True,
                        handed_on=passed.handed_on,
                    )
                    continue
            local = self.declare(name, ctype, node.token)
            aligned = max(node.aligned, align_of(ctype))
            if aligned > 8:
                self.align_up(local, ctype, aligned)
            local.fixed = node.fixed
            if (
                name.startswith(_A_TEMPORARY)
                and isinstance(ctype, PointerType)
                and isinstance(initializer, Node)
            ):
                local.taken = self.taken(initializer)
            if initializer is None:
                continue
            if isinstance(ctype, ArrayType):
                self.array_initializer(
                    self.address_of(local), ctype, initializer, node.token
                )
                continue
            if isinstance(ctype, StructType) and isinstance(initializer, tuple):
                self.struct_initializer(
                    self.address_of(local), ctype, initializer, node.token
                )
                continue
            if isinstance(initializer, tuple):
                token, items = initializer
                if len(items) != 1 or isinstance(items[0], tuple):
                    self.error(
                        "a braced initializer for a scalar needs exactly one value",
                        token,
                    )
                initializer = items[0]
            value = self.rvalue(initializer)
            if isinstance(ctype, StructType):
                # `struct P c = add(a, b);` initialises from another object of
                # the same type, which is the same copy an assignment makes.
                # Read as a scalar it went looking for a word to store, and
                # reported the initializer as a value of a type it could not
                # take.
                if not isinstance(value.ctype, StructType) or value.ctype is not ctype:
                    self.error(
                        f"the initializer for {name!r} needs {ctype}, but this "
                        f"is {value.ctype}",
                        node.token,
                    )
                if self.copied_by_code(
                    ctype,
                    self.address_of(local),
                    value.expr,
                    node.token,
                    construct=True,
                ):
                    continue
                self.copy_bytes(ctype, self.address_of(local), value.expr)
                continue
            stored = self.assign_convert(
                value, ctype, node.token, f"the initializer for {name!r}"
            )
            self.emit(
                HeapStore(
                    self.address_of(local),
                    self.stored_bits(stored, ctype),
                    size_of(ctype),
                )
            )

    # --- file-scope objects ------------------------------------------------
    #
    # An object with static storage duration is initialized before the program
    # starts, so its initializer has to be a constant expression: there is
    # nothing running yet that could evaluate anything else. py2bin honours
    # that literally -- it lowers the initializer, then requires the result to
    # be a value the compiler already knows, and rejects anything else with a
    # file:line:col error rather than quietly running it at start-up.

    def declare_globals(self) -> None:
        """Give every file-scope object its storage, then its initial value."""

        entries = list(self.unit.globals.values())
        for entry in entries:
            ctype = entry.ctype
            if isinstance(ctype, VoidType):
                self.error(f"{entry.name!r} cannot have type void", entry.token)
            if isinstance(ctype, ArrayType) and ctype.count is None:
                ctype = self.deduce_array(ctype, entry.initializer, entry.token, True)
                entry.ctype = ctype
            self.statics[entry.name] = Local(
                ctype, self.allocate_static(ctype, entry.token, entry.aligned), static=True
            )
        # Every offset is fixed before any initializer is lowered, so one
        # object's initializer may take the address of another.
        for entry in entries:
            self.initialize_global(entry)
        self.declare_stored_locals()

    def declare_stored_locals(self) -> None:
        """Give every `static` inside a block its storage and its first value.

        Here, with the file-scope objects, rather than where the declaration
        stands: C11 6.2.4p3 gives a static local its initial value before the
        program starts, and a store written where the declaration is would run
        it again on every call - which is what a static local exists not to do.
        """

        for function in self.unit.functions.values():
            if function.body is None:
                continue
            for node in _stored_declarations(function.body):
                for ctype, name, initializer in node.entries:
                    if isinstance(ctype, ArrayType) and ctype.count is None:
                        ctype = self.deduce_array(ctype, initializer, node.token, True)
                    key = (id(node), name)
                    if key in self.stored_locals:
                        continue
                    local = Local(
                        ctype, self.allocate_static(ctype, node.token, node.aligned), static=True
                    )
                    self.stored_locals[key] = local
                    if initializer is not None:
                        self.aggregate_initializer(
                            GlobalAddress(local.slot),
                            ctype,
                            initializer,
                            node.token,
                            static=True,
                        )

    def initialize_global(self, entry: GlobalObject) -> None:
        local = self.statics[entry.name]
        ctype = local.ctype
        base = GlobalAddress(local.slot)
        initializer = entry.initializer
        if initializer is None:
            # C gives a static object with no initializer the value zero, and
            # the block already holds zero everywhere.
            return
        if isinstance(ctype, ArrayType):
            self.array_initializer(base, ctype, initializer, entry.token, static=True)
            return
        if isinstance(ctype, StructType):
            self.struct_initializer(
                base, ctype, initializer, entry.token, static=True
            )
            return
        if isinstance(initializer, tuple):
            token, items = initializer
            if len(items) != 1 or isinstance(items[0], tuple):
                self.error(
                    "a braced initializer for a scalar needs exactly one value",
                    token,
                )
            initializer = items[0]
        stored = self.static_value(
            initializer, ctype, entry.token, f"the initializer for {entry.name!r}"
        )
        bits = self.stored_bits(stored, ctype)
        if bits == IntConstant(0):
            return  # already zero
        self.emit(HeapStore(base, bits, size_of(ctype)))

    def static_value(
        self, node: Node, ctype: CType, token: Token, what: str
    ) -> IntExpression | FloatExpression:
        """Lower a static-storage initializer and insist that it be constant."""

        saved_operations = self.operations
        self.operations = []
        try:
            value = self.rvalue(node)
            converted = self.assign_convert(value, ctype, token, what)
        finally:
            emitted = self.operations
            self.operations = saved_operations
        if not emitted:
            converted = _folded_arithmetic(converted)
        if emitted or not _is_link_constant(converted):
            self.error(
                f"{what} must be a constant expression: it initializes an object "
                "with static storage duration, which C gives its value before "
                "the program starts running",
                token,
            )
        return converted

    def deduce_array(
        self,
        ctype: ArrayType,
        initializer: object,
        token: Token,
        static: bool = False,
    ) -> ArrayType:
        if isinstance(initializer, tuple):
            items = initializer[1]
            self.in_declaration_order(ctype, items, token, static)
            if isinstance(ctype.element, (ArrayType, StructType)) and any(
                not isinstance(one, (tuple, StringLiteral)) for one in items
            ):
                # `struct P list[] = {1, 2, 3, 4}` is two of them, not four:
                # counted once the braces it leaves out are back.
                rebuilt: "list[object]" = []
                index = 0
                while index < len(items):
                    began = index
                    taken, index = self.taken_for(
                        ctype.element, items, index, token, static
                    )
                    if index == began:
                        break
                    rebuilt.append(taken)
                items[:] = rebuilt
            return ArrayType(ctype.element, max(1, len(items)))
        if isinstance(initializer, StringLiteral) and _string_fits(
            initializer, ctype.element, self.target
        ):
            size = size_of(ctype.element) or 1
            return ArrayType(
                ctype.element, len(initializer.bytes_for(self.target)) // size
            )
        self.error(
            "an array without a length needs a braced initializer (or a string "
            "literal for a character array) to deduce it from",
            token,
        )

    def aggregate_initializer(
        self,
        base: "IntExpression",
        ctype: "CType",
        initializer: object,
        token: Token,
        *,
        static: bool = False,
    ) -> None:
        """Initialize whatever is at ``base``, of whatever shape it is.

        An array, a struct, or a scalar. Written as one entry point because a
        member may be any of the three and C nests them freely.
        """

        if isinstance(ctype, ArrayType):
            self.array_initializer(base, ctype, initializer, token, static=static)
            return
        if isinstance(ctype, StructType):
            if not static and self.is_one_of(ctype, initializer):
                # An object of that type, copied whole.
                source = self.rvalue(initializer)
                if not self.copied_by_code(
                    ctype, base, source.expr, token, construct=True,
                    taken=self.takes_from(initializer),
                ):
                    self.copy_bytes(ctype, base, source.expr)
                return
            if not isinstance(initializer, tuple):
                self.error(
                    f"{ctype} needs a braced initializer, not a single value",
                    token,
                )
            self.struct_initializer(base, ctype, initializer, token, static=static)
            return
        if isinstance(initializer, tuple):
            _brace, items = initializer
            if len(items) != 1 or isinstance(items[0], tuple):
                self.error(
                    "a braced initializer for a scalar needs exactly one value",
                    token,
                )
            initializer = items[0]
        if static:
            stored = self.static_value(initializer, ctype, token, "the initializer")
        else:
            stored = self.assign_convert(
                self.rvalue(initializer), ctype, token, "the initializer"
            )
        bits = self.stored_bits(stored, ctype)
        if static and bits == IntConstant(0):
            return
        self.emit(HeapStore(base, bits, size_of(ctype)))

    def packed_unit(
        self,
        members: "list[Member]",
        position: int,
        items: "list[object]",
        index: int,
        token: Token,
        static: bool = True,
    ) -> "tuple[IntExpression, int]":
        """One store's worth of bitfields, and how many values it used.

        A constant where the object is static, as C asks. An automatic one
        may be given anything - `struct flags f = { on, mode + 1 };` - and
        asked for a constant there, that was refused.
        """

        offset = members[position].offset
        size = size_of(members[position].ctype)
        combined: IntExpression = IntConstant(0)
        while position < len(members) and index < len(items):
            member = members[position]
            if member.width is None or member.offset != offset or (
                size_of(member.ctype) != size
            ):
                break
            if member.name.startswith(_UNNAMED_BITFIELD):
                position += 1
                continue
            what = f"the value for {member.name!r}"
            if static:
                value = self.static_value(items[index], member.ctype, token, what)
            else:
                value = self.assign_convert(
                    self.rvalue(items[index]), member.ctype, token, what
                )
            mask = (1 << member.width) - 1
            combined = _binary(
                "or",
                combined,
                _binary(
                    "lshift",
                    _binary("and", value, IntConstant(mask)),
                    IntConstant(member.bit),
                ),
            )
            position += 1
            index += 1
        return combined, index

    def is_one_of(self, ctype: "StructType", item: object) -> bool:
        """Whether `item` is an expression whose value is a `ctype`.

        C11 6.7.9p13: a struct inside an array or another struct may be given
        by one, `struct P list[2] = {p, make()};`, and the braces are not then
        taken to have been left out.
        """

        return (
            isinstance(item, Node)
            and not isinstance(item, (StringLiteral, IntLiteral))
            and self.type_unevaluated(item) is ctype
        )

    def taken_for(
        self,
        ctype: "CType",
        items: "list[object]",
        index: int,
        token: Token,
        static: bool = False,
    ) -> "tuple[object, int]":
        """One sub-object's initializer, taken off the front of a flat list.

        C lets the inner braces go: `struct S a = {1, 2};` where `S` holds an
        array of three fills the first two elements of that array. The rule is
        that a value standing where an aggregate goes is not that aggregate -
        it is the first thing *inside* it, and as many values as it needs are
        taken. Written out again with the braces put back, so everything
        below reads one value per member and nothing there has to know.
        """

        if index >= len(items):
            return None, index
        item = items[index]
        if isinstance(item, Designated):
            # A designator ends whatever was being filled with the braces
            # left out: it names its own place in the list it is written in.
            return None, index
        # Braces that are written are the sub-object's own, whatever it is.
        if isinstance(item, tuple):
            return item, index + 1
        if isinstance(ctype, ArrayType) and ctype.count is not None:
            # `char name[4]` takes a string as one value, not four.
            if isinstance(item, StringLiteral):
                return item, index + 1
            gathered: "list[object]" = []
            for _ in range(ctype.count):
                if index >= len(items):
                    break
                taken, index = self.taken_for(
                    ctype.element, items, index, token, static
                )
                if taken is None:
                    break
                gathered.append(taken)
            return (token, gathered), index
        if isinstance(ctype, StructType) and ctype.members is not None:
            if not static and self.is_one_of(ctype, item):
                return item, index + 1
            members = list(ctype.members)
            if ctype.is_union:
                members = members[:1]
            gathered = []
            for member in members:
                if member.name.startswith(_UNNAMED_BITFIELD):
                    continue
                if index >= len(items):
                    break
                taken, index = self.taken_for(
                    member.ctype, items, index, token, static
                )
                if taken is None:
                    break
                gathered.append(taken)
            return (token, gathered), index
        return item, index + 1

    def in_declaration_order(
        self,
        ctype: "CType",
        items: "list[object]",
        token: Token,
        static: bool = False,
    ) -> None:
        """Rewrite a list that uses designators as the list without them.

        `{ .y = 2, .x = 1 }` is `{1, 2}`, and `{ [3] = 7 }` is `{0, 0, 0, 7}`:
        a designator says where the next value goes, a value without one goes
        after the last, and what nothing names is zero. Written back in
        declaration order - in place, so it is done once however many times
        the list is read - everything below this reads one value per slot and
        does not have to know a designator was ever written. A union is not
        done here: which member it names is the whole of what it says.
        """

        if not any(isinstance(one, Designated) for one in items):
            return
        if isinstance(ctype, ArrayType):
            names: "list[str] | None" = None
            held_at = lambda position: ctype.element
            room = ctype.count
        elif isinstance(ctype, StructType) and ctype.members is not None:
            members = [
                one for one in ctype.members
                if not one.name.startswith(_UNNAMED_BITFIELD)
            ]
            names = [one.name for one in members]
            held_at = lambda position: members[position].ctype
            room = len(members)
        else:
            self.error(
                f"a designator needs an array or a struct to name a part of, "
                f"and this initializes {ctype}",
                token,
            )
        placed: "dict[int, object]" = {}
        cursor = 0
        index = 0
        while index < len(items):
            item = items[index]
            if isinstance(item, Designated):
                first, rest = item.path[0], item.path[1:]
                if names is None:
                    if not isinstance(first, int):
                        self.error(
                            f"`.{first}` names a member, and this is an array; "
                            f"an element is named `[index]`",
                            item.token,
                        )
                    position = first
                else:
                    if isinstance(first, int):
                        self.error(
                            f"`[{first}]` names an element, and {ctype} is not "
                            f"an array; a member is named `.name`",
                            item.token,
                        )
                    if first not in names:
                        self.error(f"{ctype} has no member {first!r}", item.token)
                    position = names.index(first)
                if room is not None and position >= room:
                    self.error(
                        f"`[{position}]` is past the end of an array of {room}",
                        item.token,
                    )
                if rest:
                    # The designator goes on into what it names: that part
                    # gets a list of its own, or one more entry in the list
                    # an earlier designator began.
                    deeper = Designated(item.token, list(rest), item.value)
                    before = placed.get(position)
                    if isinstance(before, tuple):
                        placed[position] = (before[0], [*before[1], deeper])
                    else:
                        placed[position] = (item.token, [deeper])
                else:
                    placed[position] = item.value
                cursor = position + 1
                index += 1
                continue
            if room is not None and cursor >= room:
                self.error(
                    f"the initializer has a value past the last of the {room} "
                    f"that {ctype} holds",
                    token,
                )
            taken, index = self.taken_for(
                held_at(cursor), items, index, token, static
            )
            placed[cursor] = taken
            cursor += 1
        ordered: "list[object]" = []
        for position in range(max(placed) + 1):
            if position in placed:
                ordered.append(placed[position])
                continue
            held = held_at(position)
            ordered.append(
                (token, [])
                if isinstance(held, (ArrayType, StructType))
                else IntLiteral(token, 0, INT)
            )
        items[:] = ordered

    def union_member_named(
        self, ctype: StructType, items: "list[object]", token: Token
    ) -> "tuple[Member, object] | None":
        """The member `{ .name = value }` gives a union, and what it is given."""

        if not (ctype.is_union and items and isinstance(items[0], Designated)):
            return None
        if len(items) != 1:
            self.error(
                "a union holds one member at a time, and this initializer "
                "gives it more than one",
                token,
            )
        item = items[0]
        first, rest = item.path[0], item.path[1:]
        for member in ctype.members or ():
            if member.name == first:
                value = (
                    (item.token, [Designated(item.token, list(rest), item.value)])
                    if rest
                    else item.value
                )
                return member, value
        self.error(f"{ctype} has no member {first!r}", item.token)

    def with_braces_put_back(
        self,
        ctype: "CType",
        items: "list[object]",
        slots: "list[CType]",
        token: Token,
        static: bool = False,
    ) -> "list[object]":
        """That list with one entry per slot, or as it was if it is that already.

        Nothing to do for the ordinary case, which is one value per member and
        braces around anything nested - so a program that writes them all out
        goes through untouched.
        """

        if not any(
            isinstance(held, (ArrayType, StructType))
            and position < len(items)
            and not isinstance(items[position], tuple)
            and not isinstance(items[position], StringLiteral)
            for position, held in enumerate(slots)
        ):
            return items
        rebuilt: "list[object]" = []
        index = 0
        for held in slots:
            if index >= len(items):
                break
            taken, index = self.taken_for(held, items, index, token, static)
            if taken is None:
                break
            rebuilt.append(taken)
        if index < len(items):
            # More values than the object has room for, counted the way C
            # counts them once the braces are back. Said here rather than
            # left to the checks below, which would see the shorter list.
            self.error(
                f"the initializer has {len(items)} values but {ctype} holds "
                f"{index}",
                token,
            )
        return rebuilt

    def struct_initializer(
        self,
        base: "IntExpression",
        ctype: StructType,
        initializer: object,
        token: Token,
        *,
        static: bool = False,
    ) -> None:
        """`struct P a = {1, 2};` - each value goes to the member it lines up with.

        In declaration order, which is what C says the braces mean without
        designators. A union takes one value, for its first member, because
        every member of one starts at the same place.
        """

        if ctype.members is None:
            self.error(f"{ctype} is not complete here", token)
        if isinstance(initializer, StringLiteral) or not isinstance(initializer, tuple):
            self.error(f"{ctype} needs a braced initializer", token)
        _brace, items = initializer
        chosen = self.union_member_named(ctype, items, token)
        if chosen is not None:
            member, value = chosen
            if not static and ctype.size:
                self.emit_bytes(base, 0, b"\0" * ctype.size)
            self.aggregate_initializer(
                base, member.ctype, value, token, static=static
            )
            return
        self.in_declaration_order(ctype, items, token, static)
        members = list(ctype.members)
        if ctype.is_union:
            members = members[:1]
        named = [
            one for one in members if not one.name.startswith(_UNNAMED_BITFIELD)
        ]
        items = self.with_braces_put_back(
            ctype, list(items), [one.ctype for one in named], token, static
        )
        if len(items) > len(named):
            self.error(
                f"the initializer has {len(items)} values but {ctype} holds "
                f"{len(named)}",
                token,
            )
        index = 0
        #: Where the unit of bitfields written last begins, and how far the
        #: object has been written. One store writes every bitfield sharing a
        #: unit, so the members after the first in it have had their values
        #: taken already: visited again, each took the *next* member's value
        #: and wrote the whole unit over - `{1, 5, 17, 9}` into two bitfields
        #: between two ints stored 0 and 9 in the bitfields and nothing in
        #: the last int.
        packed_at: "tuple[int, int | None] | None" = None
        written_to = 0
        for position, member in enumerate(members):
            if member.name.startswith(_UNNAMED_BITFIELD):
                # Padding: C gives it no value, so it takes none of the list.
                continue
            unit = (member.offset, size_of(member.ctype))
            if member.width is not None and unit == packed_at:
                continue
            if index >= len(items):
                break
            written_before = written_to
            written_to = max(written_to, member.offset + (size_of(member.ctype) or 0))
            where = (
                base
                if member.offset == 0
                else _binary("add", base, IntConstant(member.offset))
            )
            if member.width is not None:
                # Every bitfield sharing this unit is written by one store:
                # storing them one at a time would each write the whole unit
                # and the last would be the only one left.
                taken = self.packed_unit(
                    members, position, items, index, token, static
                )
                holds = taken[0]
                if member.offset < written_before:
                    # `char c; unsigned b : 5;` - the unit begins in bytes that
                    # hold members written already, which stay as they are.
                    holds = self.materialize(holds)
                    if not static and written_to > written_before:
                        self.emit_bytes(
                            base, written_before, b"\0" * (written_to - written_before)
                        )
                    holds = _binary(
                        "or", self.load(member.ctype, where).expr, holds
                    )
                self.emit(HeapStore(where, holds, size_of(member.ctype)))
                index = taken[1]
                packed_at = unit
                continue
            packed_at = None
            self.aggregate_initializer(
                where, member.ctype, items[index], token, static=static
            )
            index += 1
        # C zero-fills what the braces leave out; a static object already is.
        # From the end of the last member written, not from the offset of the
        # first one left out: a bitfield left out shares its unit with one
        # that was not, and zeroing from there took the written one with it.
        if static:
            return
        if ctype.size > written_to:
            self.emit_bytes(base, written_to, b"\0" * (ctype.size - written_to))

    def array_initializer(
        self,
        base: IntExpression,
        ctype: ArrayType,
        initializer: object,
        token: Token,
        *,
        static: bool = False,
    ) -> None:
        element = ctype.element
        size = size_of(element)
        if size is None:
            self.error(
                "an array of something with no size cannot be initialized; "
                "assign the elements instead",
                token,
            )
        if isinstance(initializer, StringLiteral):
            if not _string_fits(initializer, element, self.target):
                self.error(
                    f"a {initializer.kind or 'plain'} string literal cannot "
                    f"initialize an array of {element}",
                    token,
                )
            data = initializer.bytes_for(self.target)
            width = size_of(element) or 1
            if len(data) > ctype.count * width:
                self.error(
                    f"the initializer is {len(data)} bytes but the array holds "
                    f"{ctype.count * width}",
                    token,
                )
            self.emit_bytes(
                base,
                0,
                data + b"\0" * (ctype.count * width - len(data)),
                skip_zero=static,
            )
            return
        if not isinstance(initializer, tuple):
            self.error(
                "an array needs a braced initializer, not a single value", token
            )
        _brace, items = initializer
        # `{ (struct P){ 1, 2 }, ... }` - an element written as an object of
        # the element's own type is filled with what that object would have
        # been filled with, so the braces are the initializer.
        items = [
            one.initializer
            if isinstance(one, CompoundLiteral)
            and one.ctype == ctype.element
            and isinstance(one.initializer, tuple)
            else one
            for one in items
        ]
        self.in_declaration_order(ctype, items, token, static)
        # Only an array *of* aggregates can have braces left out, and asked
        # first so a million-element array of ints does not have a slot
        # written down for each of them to answer a question with one shape.
        if isinstance(ctype.element, (ArrayType, StructType)) and any(
            not isinstance(one, (tuple, StringLiteral)) for one in items
        ):
            items = self.with_braces_put_back(
                ctype, list(items), [ctype.element] * ctype.count, token, static
            )
        if len(items) > ctype.count:
            self.error(
                f"the initializer has {len(items)} values but the array holds "
                f"{ctype.count}",
                token,
            )
        for position, item in enumerate(items):
            if isinstance(item, tuple) or isinstance(element, (StructType, ArrayType)):
                # An array of structs, or of arrays: each element is itself an
                # aggregate and is initialized the same way this one is.
                self.aggregate_initializer(
                    _binary("add", base, IntConstant(position * size)),
                    element,
                    item,
                    token,
                    static=static,
                )
                continue
            what = f"initializer element {position}"
            if static:
                stored = self.static_value(item, element, token, what)
            else:
                stored = self.assign_convert(
                    self.rvalue(item), element, token, what
                )
            bits = self.stored_bits(stored, element)
            if static and bits == IntConstant(0):
                # The static block arrives zero-filled from the kernel.
                continue
            self.emit(
                HeapStore(
                    _binary("add", base, IntConstant(position * size)),
                    bits,
                    size,
                )
            )
        # C zero-fills whatever the braces leave out. A static object is
        # already zero everywhere, so only an automatic one needs the fill.
        filled = len(items) * size
        if not static:
            self.emit_bytes(base, filled, b"\0" * (ctype.count * size - filled))

    def emit_bytes(
        self,
        base: IntExpression,
        offset: int,
        data: bytes,
        *,
        skip_zero: bool = False,
    ) -> None:
        """Store a constant byte image, using the widest aligned store each time.

        A byte-at-a-time fill of ``char page[2048] = {0}`` would be two thousand
        instructions. Both architectures py2bin emits for are little-endian, so
        a chunk of the image packs into one store in source order.

        ``skip_zero`` drops the stores that would write zero, which is what the
        static storage block already holds; it must not be used for an
        automatic object, whose bytes start out as whatever the frame held.
        """

        start = offset
        end = offset + len(data)
        while offset < end:
            for width in (8, 4, 2, 1):
                if offset % width == 0 and offset + width <= end:
                    chunk = data[offset - start : offset - start + width]
                    if skip_zero and not any(chunk):
                        offset += width
                        break
                    self.emit(
                        HeapStore(
                            _binary("add", base, IntConstant(offset)),
                            _constant(int.from_bytes(chunk, "little")),
                            width,
                        )
                    )
                    offset += width
                    break

    def if_statement(self, node: If) -> None:
        test = self.scalar(node.test, "an 'if' condition")
        otherwise = self.new_label("else")
        self.emit(JumpIfFalse(self.truth(test), otherwise))
        self.statement(node.body)
        if node.alternative is None:
            self.emit(Label(otherwise))
            return
        end = self.new_label("endif")
        self.emit(Jump(end))
        self.emit(Label(otherwise))
        self.statement(node.alternative)
        self.emit(Label(end))

    def while_statement(self, node: While) -> None:
        top = self.new_label("while")
        end = self.new_label("while_end")
        self.emit(Label(top))
        test = self.scalar(node.test, "a 'while' condition")
        self.emit(JumpIfFalse(self.truth(test), end))
        self.break_targets.append(end)
        self.continue_targets.append(top)
        self.statement(node.body)
        self.break_targets.pop()
        self.continue_targets.pop()
        self.emit(Jump(top))
        self.emit(Label(end))

    def do_while_statement(self, node: DoWhile) -> None:
        top = self.new_label("do")
        again = self.new_label("do_test")
        end = self.new_label("do_end")
        self.emit(Label(top))
        self.break_targets.append(end)
        self.continue_targets.append(again)
        self.statement(node.body)
        self.break_targets.pop()
        self.continue_targets.pop()
        self.emit(Label(again))
        test = self.scalar(node.test, "a 'do while' condition")
        self.emit(JumpIfFalse(self.truth(test), end))
        self.emit(Jump(top))
        self.emit(Label(end))

    def for_statement(self, node: For) -> None:
        """A C ``for`` is a ``while`` with an initializer and a step.

        It is emphatically not Python's ``for``: the initializer runs even when
        the body never does, the body may change the counter, and the counter
        keeps the first value that failed the test.
        """

        self.scopes.append({})  # C99 scope for a declaration in the initializer
        if node.initializer is not None:
            self.statement(node.initializer)
        top = self.new_label("for")
        step = self.new_label("for_step")
        end = self.new_label("for_end")
        self.emit(Label(top))
        if node.test is not None:
            test = self.scalar(node.test, "a 'for' condition")
            self.emit(JumpIfFalse(self.truth(test), end))
        self.break_targets.append(end)
        self.continue_targets.append(step)
        self.statement(node.body)
        self.break_targets.pop()
        self.continue_targets.pop()
        self.emit(Label(step))
        if node.step is not None:
            self.expression_statement(node.step)
        self.emit(Jump(top))
        self.emit(Label(end))
        self.scopes.pop()

    def switch_statement(self, node: Switch) -> None:
        control = self.rvalue(node.control)
        if not is_integer(control.ctype):
            self.error(
                f"a 'switch' needs an integer control expression, not "
                f"{control.ctype}",
                node.token,
            )
        ctype = promote(control.ctype)
        slot = self.new_temp()
        self.emit(Store(slot, self.fit(control.expr, ctype)))
        mark = len(self.operations)
        end = self.new_label("switch_end")
        context = SwitchContext(ctype, [], None, set())
        self.switches.append(context)
        self.break_targets.append(end)
        self.statement(node.body)
        self.break_targets.pop()
        self.switches.pop()
        dispatch: list[Operation] = [
            JumpIfFalse(IntCompare("ne", IntLoad(slot), IntConstant(value)), label)
            for value, label in context.cases
        ]
        dispatch.append(Jump(context.default or end))
        self.operations[mark:mark] = dispatch
        self.emit(Label(end))

    def labeled_statement(self, node: Labeled) -> None:
        if node.kind == "label":
            context = self.functions[-1]
            name = str(node.value)
            if name in context.defined:
                self.error(f"label {name!r} is defined twice", node.token)
            context.defined.add(name)
            target = context.labels.setdefault(name, self.new_label(f"goto_{name}"))
            self.emit(Label(target))
        elif node.kind == "case":
            if not self.switches:
                self.error("'case' is not inside a switch", node.token)
            context = self.switches[-1]
            raw = ConstantEvaluator(self.filename, self.enumerators).value(node.value)
            value = _s64(_wrap(raw, context.ctype.size, context.ctype.signed))
            if value in context.seen:
                self.error(f"duplicate case value {raw}", node.token)
            context.seen.add(value)
            label = self.new_label("case")
            context.cases.append((value, label))
            self.emit(Label(label))
        else:
            if not self.switches:
                self.error("'default' is not inside a switch", node.token)
            context = self.switches[-1]
            if context.default is not None:
                self.error("a switch has at most one 'default'", node.token)
            label = self.new_label("default")
            context.default = label
            self.emit(Label(label))
        if node.statement is not None:
            self.statement(node.statement)

    def return_statement(self, node: Return) -> None:
        context = self.functions[-1]
        if node.value is None:
            if not isinstance(context.function.result, VoidType):
                self.error(
                    f"{context.function.name}() returns "
                    f"{context.function.result}, so 'return' needs a value",
                    node.token,
                )
            if context.call_body:
                self.emit(IRReturn(None))
                return
            self.emit(Jump(context.return_label))
            return
        if isinstance(context.function.result, VoidType):
            if self.cplusplus and isinstance(
                self.type_unevaluated(node.value), VoidType
            ):
                # `return log(x);` where both answer nothing: C++ says it is
                # the call, and then the return.
                self.rvalue(node.value)
                self.return_statement(dataclasses.replace(node, value=None))
                return
            self.error(
                f"{context.function.name}() returns void and cannot return a value",
                node.token,
            )
        value = self.rvalue(node.value)
        result = context.function.result
        if isinstance(result, StructType):
            self.return_aggregate(context, result, value, node)
            return
        stored = self.assign_convert(value, result, node.token, "this 'return'")
        if context.is_main:
            if self.registers_at_exit():
                stored = self.materialize(stored)
                self.run_at_exit(node.token)
            self.emit(ExitValue(stored))
            return
        # A floating result travels back in the integer result register as the
        # bit pattern of the declared result type, which is what direct_call
        # and inline() both read it back as.
        stored = self.stored_bits(stored, result)
        if context.call_body:
            self.emit(IRReturn(stored))
            return
        assert context.result_slot is not None
        self.emit(Store(context.result_slot, stored))
        self.emit(Jump(context.return_label))

    def return_aggregate(
        self,
        context: FunctionContext,
        result: "StructType",
        value: Value,
        node: Return,
    ) -> None:
        """Write the answer into the room the caller passed the address of.

        The object being returned lives in this frame and this frame is about
        to end, so the copy has to happen before the return rather than at the
        call site: by the time the caller could read it there is nothing left
        to read.
        """

        if not isinstance(value.ctype, StructType) or value.ctype is not result:
            self.error(
                f"this 'return' needs {result}, but this is {value.ctype}",
                node.token,
            )
        held = self.lookup(_RESULT_POINTER)
        assert held is not None
        if not self.copied_by_code(
            result,
            self.load(held.ctype, SlotAddress(held.slot)).expr,
            value.expr,
            node.token,
            construct=True,
        ):
            self.copy_bytes(
                result,
                self.load(held.ctype, SlotAddress(held.slot)).expr,
                value.expr,
            )
        if context.call_body:
            self.emit(IRReturn(None))
            return
        self.emit(Jump(context.return_label))

    # --- printf ---

    #: Where a conversion is built. Wide enough for the longest number plus
    #: the widest field a program may pad it to, because the padding is
    #: written into the same buffer, in front of what it pads.
    _BUFFER_BYTES = 32 + _MAXIMUM_FIELD

    def print_buffer(self) -> int:
        if self.buffer_slot is None:
            self.buffer_slot = self.allocate(self._BUFFER_BYTES)
        return self.buffer_slot

    def put(self, payload: bytes) -> None:
        """Write literal bytes: to stdout, or into the buffer a sink names.

        Into a buffer they go one at a time. The text between conversions in
        a format is short, and so is the widest field, so a store apiece is
        smaller than the loop and the address it would need.
        """

        if self.sink is None:
            self.emit(Write(payload, self.out_fd))
            return
        for byte in payload:
            self.put_byte(IntConstant(byte))

    def put_byte(self, character: IntExpression) -> None:
        """One byte into the sink, kept if it fits and counted either way."""

        buffer, limit, count = self.sink
        past = self.new_label("sink_byte_past")
        self.emit(
            JumpIfFalse(
                IntCompare(
                    "lt",
                    _binary("add", IntLoad(count), IntConstant(1)),
                    IntLoad(limit),
                ),
                past,
            )
        )
        self.emit(
            HeapStore(
                _binary(
                    "add",
                    IntLoad(buffer),
                    _binary("mul", IntLoad(count), IntConstant(self.sink_width)),
                ),
                character,
                self.sink_width,
            )
        )
        self.emit(Label(past))
        self.emit(Store(count, _binary("add", IntLoad(count), IntConstant(1))))

    def put_runtime(
        self, address: IntExpression, length: IntExpression, read: int = 1
    ) -> None:
        """Write `length` bytes from `address`, wherever the output is going.

        Into a buffer, the copy stops at what the caller said it holds and the
        count keeps rising past it: `snprintf` answers the length it would
        have written, which is what lets a caller ask how much room to make.
        """

        if self.sink is None:
            self.emit(WriteRuntime(address, length, self.out_fd))
            return
        buffer, limit, count = self.sink
        source = self.new_temp()
        left = self.new_temp()
        self.emit(Store(source, address))
        self.emit(Store(left, length))
        top = self.new_label("sink")
        end = self.new_label("sink_end")
        past = self.new_label("sink_past")
        self.emit(Label(top))
        self.emit(JumpIfFalse(IntCompare("gt", IntLoad(left), IntConstant(0)), end))
        # One short of the limit: the last byte of the buffer is the NUL.
        self.emit(
            JumpIfFalse(
                IntCompare(
                    "lt",
                    _binary("add", IntLoad(count), IntConstant(1)),
                    IntLoad(limit),
                ),
                past,
            )
        )
        self.emit(
            HeapStore(
                _binary(
                    "add",
                    IntLoad(buffer),
                    _binary("mul", IntLoad(count), IntConstant(self.sink_width)),
                ),
                HeapLoad(IntLoad(source), read),
                self.sink_width,
            )
        )
        self.emit(Label(past))
        self.emit(Store(count, _binary("add", IntLoad(count), IntConstant(1))))
        self.emit(Store(source, _binary("add", IntLoad(source), IntConstant(read))))
        # The loop below repeats from here.
        self.emit(Store(left, _binary("sub", IntLoad(left), IntConstant(1))))
        self.emit(Jump(top))
        self.emit(Label(end))

    def formatted_into(self, node: Call, bounded: bool) -> Value:
        """`sprintf` and `snprintf`: the same formatting, into a buffer.

        C answers the length that *would* have been written, so a caller can
        ask how much room to make; the copy stops at the room there is, and
        the terminator goes at the end of what was kept.
        """

        wide = node.name in _WIDE_BUFFER
        # `swprintf_s(buffer, L"...")` is C++'s array overload: the room is
        # the array's own size and is not written at the call. Told apart by
        # what sits second - a size, or the format itself.
        if wide and len(node.arguments) >= 2 and isinstance(
            node.arguments[1], StringLiteral
        ):
            bounded = False
        wanted = 3 if bounded else 2
        if len(node.arguments) < wanted:
            self.error(
                f"{node.name} needs a buffer{', a size' if bounded else ''} "
                f"and a format",
                node.token,
            )
        target = self.rvalue(node.arguments[0])
        if not isinstance(target.ctype, PointerType):
            self.error(
                f"{node.name} writes through a pointer, not {target.ctype}",
                node.token,
            )
        buffer = self.new_temp()
        self.emit(Store(buffer, target.expr))
        limit = self.new_temp()
        if bounded:
            room = self.rvalue(node.arguments[1])
            if not is_integer(room.ctype):
                self.error(
                    f"{node.name} needs a size, not {room.ctype}", node.token
                )
            self.emit(Store(limit, room.expr))
        else:
            # `sprintf` has no limit. Said as a number rather than as a
            # special case, so the copy is the same code either way. The
            # array overload does have one - the array's own length - and
            # saying so is the whole reason a program reaches for it.
            self.emit(Store(limit, IntConstant(self.room_in(node.arguments[0]))))
        count = self.new_temp()
        self.emit(Store(count, IntConstant(0)))
        held, self.sink = self.sink, (buffer, limit, count)
        was, self.sink_width = self.sink_width, (
            wchar_for(self.target).size if wide else 1
        )
        try:
            self.printf(
                Call(node.token, node.name, list(node.arguments[wanted - 1:]))
            )
        finally:
            self.sink = held
            self.sink_width = was
        # The terminator goes where the copy stopped, which is the shorter of
        # what was written and one less than the room. `snprintf(b, 0, ...)`
        # writes nothing at all, which is what C says a size of zero means.
        past = self.new_label("no_terminator")
        self.emit(JumpIfFalse(IntCompare("gt", IntLoad(limit), IntConstant(0)), past))
        stop = self.new_temp()
        self.emit(Store(stop, IntLoad(count)))
        fits = self.new_label("terminator_fits")
        self.emit(
            JumpIfFalse(
                IntCompare(
                    "gt",
                    IntLoad(count),
                    _binary("sub", IntLoad(limit), IntConstant(1)),
                ),
                fits,
            )
        )
        self.emit(Store(stop, _binary("sub", IntLoad(limit), IntConstant(1))))
        self.emit(Label(fits))
        width = wchar_for(self.target).size if wide else 1
        self.emit(
            HeapStore(
                _binary(
                    "add",
                    IntLoad(buffer),
                    _binary("mul", IntLoad(stop), IntConstant(width)),
                ),
                IntConstant(0),
                width,
            )
        )
        self.emit(Label(past))
        return Value(INT, IntLoad(count))

    def room_in(self, node: object) -> int:
        """How many characters the array being written to holds.

        Only where the buffer is a name that holds an array: that is what the
        overload taking no size is for, and anything else is refused rather
        than given a number nobody wrote.
        """

        if isinstance(node, Identifier):
            local = self.lookup(node.name)
            held = local.ctype if local is not None else None
            if isinstance(held, ArrayType) and held.count:
                return held.count
        self.error(
            "this form of the call takes its room from the array it writes "
            "to, and the first argument is not one; pass the count instead",
            getattr(node, "token", None),
        )
        return 0

    def fprintf(self, node: Call) -> None:
        """`fprintf(stream, format, ...)`: printf, to the stream's descriptor.

        Which stream is read when the call runs - a FILE * may be either -
        and the formatting is written once for each, so the arguments are
        worked out once, on the path taken.
        """

        if len(node.arguments) < 2:
            self.error("fprintf needs a stream and a format", node.token)
        stream = self.rvalue(node.arguments[0])
        if not (
            isinstance(stream.ctype, PointerType)
            and isinstance(stream.ctype.target, StructType)
            and stream.ctype.target.name == "__py2bin_file"
        ):
            self.error(
                f"fprintf writes to a FILE *, not {stream.ctype}", node.token
            )
        field = stream.ctype.target.member("__py2bin_fd")
        if field is None:
            self.error("this FILE has no descriptor in it", node.token)
        held = self.materialize(stream.expr)
        descriptor = HeapLoad(
            _binary("add", held, IntConstant(field.offset)), 4
        )
        to_stdout = self.new_label("fprintf_stdout")
        done = self.new_label("fprintf_done")
        self.emit(
            JumpIfFalse(IntCompare("eq", descriptor, IntConstant(2)), to_stdout)
        )
        rest = Call(node.token, "fprintf", list(node.arguments[1:]))
        was = self.out_fd
        try:
            self.out_fd = 2
            self.printf(rest)
            self.emit(Jump(done))
            self.emit(Label(to_stdout))
            self.out_fd = 1
            self.printf(rest)
        finally:
            self.out_fd = was
        self.emit(Label(done))

    def printf(self, node: Call) -> None:
        if not node.arguments or not isinstance(node.arguments[0], StringLiteral):
            self.error(
                f"{node.name} needs a literal format string; py2bin reads the "
                "format at compile time and emits the formatting code itself",
                node.token,
            )
        segments = self.parse_format(node.arguments[0])
        arguments = node.arguments[1:]
        conversions = [payload for kind, payload in segments if kind != "text"]
        # A `%*d` wants two: the width and then the value.
        expected = sum(
            (2 if one[4] is _FROM_AN_ARGUMENT else 1)
            + (1 if one[2] is _FROM_AN_ARGUMENT else 0)
            for one in conversions
        )
        if expected != len(arguments):
            self.error(
                f"printf has {expected} conversion(s) but {len(arguments)} "
                "argument(s)",
                node.token,
            )
        # C11 6.5.2.2p10 puts a sequence point after every argument is
        # evaluated and before the call, so printf may produce no output until
        # all of its arguments have been computed. Evaluating them while
        # emitting the format text would let an argument that writes to stdout
        # interleave with the literal parts. Evaluate everything first, hold
        # each result in a slot, then emit the output.
        prepared: list[object] = []
        at = 0
        for style, ctype, precision, flags, width in conversions:
            if width is _FROM_AN_ARGUMENT:
                asked = arguments[at]
                at += 1
                given = self.rvalue(asked)
                if not is_integer(given.ctype):
                    self.error(
                        "a width given as '*' is read from an int argument, "
                        f"not from {given.ctype}",
                        asked.token,
                    )
                # Pinned in a slot like every other argument, so evaluating a
                # later one cannot change the width this conversion pads to.
                width = self.materialize(self.fit(given.expr, INT))
            if precision is _FROM_AN_ARGUMENT:
                # After the width and before the value, which is C's order.
                asked = arguments[at]
                at += 1
                given = self.rvalue(asked)
                if not is_integer(given.ctype):
                    self.error(
                        "a precision given as '*' is read from an int "
                        f"argument, not from {given.ctype}",
                        asked.token,
                    )
                precision = self.materialize(self.fit(given.expr, INT))
            argument = arguments[at]
            at += 1
            value = self.rvalue(argument)
            prepared.append((style, ctype, precision, value, argument, flags, width))
        held: list[object] = []
        for style, ctype, precision, value, argument, flags, width in prepared:
            if style in ("string", "wide_string"):
                held.append((style, precision, value, argument, flags, width))
                continue
            if style in _FLOAT_CONVERSIONS:
                if not is_floating(value.ctype):
                    self.error(
                        f"a %{style} conversion needs a floating value, not "
                        f"{value.ctype}; C's printf reads a double here, and an "
                        "integer argument is undefined -- write a cast if that is "
                        "what you meant",
                        argument.token,
                    )
                # materialize_float() pins the double in a slot for the same
                # reason the integer path pins its value: a later argument must
                # not be able to change what this one formats.
                held.append(
                    (
                        style,
                        precision,
                        self.materialize_float(value.expr),
                        argument,
                        flags,
                        width,
                    )
                )
                continue
            if not is_integer(value.ctype):
                self.error(
                    f"this conversion needs an integer, not {value.ctype}",
                    argument.token,
                )
            # materialize() pins the value in a slot, so evaluating a later
            # argument cannot change what this one reads.
            held.append(
                (
                    style,
                    precision,
                    self.materialize(self.fit(value.expr, ctype)),
                    argument,
                    flags,
                    width,
                )
            )

        index = 0
        for kind, payload in segments:
            if kind == "text":
                self.put(payload)
                continue
            style, precision, value, argument, flags, width = held[index]
            index += 1
            if style in _FLOAT_CONVERSIONS:
                self.emit_floating(value, style, precision, flags, width)
                continue
            if style in ("string", "wide_string"):
                if value.null or not isinstance(value.ctype, PointerType):
                    self.error(
                        "a %s conversion needs a character pointer", argument.token
                    )
                wanted = (
                    value.ctype.target == wchar_for(self.target)
                    if style == "wide_string"
                    else _is_character(value.ctype.target)
                )
                if not wanted:
                    self.error(
                        f"a %{'l' if style == 'wide_string' else ''}s "
                        f"conversion needs a "
                        f"{'wide ' if style == 'wide_string' else ''}character "
                        f"pointer, not {value.ctype}",
                        argument.token,
                    )
                self.emit_string(
                    value.expr,
                    flags,
                    width,
                    size_of(value.ctype.target) or 1
                    if style == "wide_string"
                    else 1,
                )
                continue
            expression = value
            if style == "char":
                self.emit_character(expression, flags, width)
            elif style == "signed":
                self.emit_number(
                    expression, signed=True, base=10, upper=False,
                    flags=flags, width=width,
                )
            elif style == "unsigned":
                self.emit_number(
                    expression, signed=False, base=10, upper=False,
                    flags=flags, width=width,
                )
            else:
                self.emit_number(
                    expression, signed=False, base=16, upper=style == "HEX",
                    flags=flags, width=width,
                )

    def parse_format(self, literal: StringLiteral) -> list[tuple[str, object]]:
        segments: list[tuple[str, object]] = []
        text = bytearray()
        data = literal.data
        position = 0
        while position < len(data):
            byte = data[position]
            if byte != 0x25:  # '%'
                text.append(byte)
                position += 1
                continue
            position += 1
            if position < len(data) and data[position] == 0x25:
                text.append(0x25)
                position += 1
                continue
            flags = ""
            while position < len(data) and chr(data[position]) in "-+ #0":
                flags += chr(data[position])
                position += 1
            width: object = 0
            if position < len(data) and chr(data[position]) == "*":
                # The width comes from an argument. The format is still read
                # while compiling - what is not known then is the number, and
                # the padding loops take a count worked out at run time
                # already, so the number is the only thing that has to wait.
                position += 1
                if "0" in flags:
                    self.error(
                        "a '0' flag with a width given as '*' is not "
                        "implemented; the zeros go between the sign and the "
                        "digits, and with the width unknown the sign has been "
                        "written by then. Write the width as a number, or "
                        "drop the '0'",
                        literal.token,
                    )
                width = _FROM_AN_ARGUMENT
            while position < len(data) and chr(data[position]).isdigit():
                width = width * 10 + (data[position] - 48)
                position += 1
            if isinstance(width, int) and width > _MAXIMUM_FIELD:
                self.error(
                    f"a field width of {width} is beyond the {_MAXIMUM_FIELD} "
                    f"py2bin implements; the formatter pads inside a fixed "
                    f"frame buffer",
                    literal.token,
                )
            if "#" in flags:
                self.error(
                    "the '#' flag is not implemented; py2bin emits the "
                    "formatting itself and writes no 0x or 0 prefix",
                    literal.token,
                )
            precision: "int | _FromAnArgument | None" = None
            if position < len(data) and data[position] == 0x2E:  # '.'
                position += 1
                if position < len(data) and chr(data[position]) == "*":
                    # `%.*f`: the precision is the argument before the
                    # value, as a width given as `*` is. The formatter takes
                    # its precision from a slot already, so the number is
                    # again the only thing that waits for run time.
                    position += 1
                    precision = _FROM_AN_ARGUMENT
                else:
                    figures = ""
                    while position < len(data) and chr(data[position]).isdigit():
                        figures += chr(data[position])
                        position += 1
                    # C reads an omitted precision after the period as zero.
                    precision = int(figures) if figures else 0
            length = ""
            while position < len(data) and chr(data[position]) in "hlzjtL":
                length += chr(data[position])
                position += 1
            if position >= len(data):
                self.error("printf format ends inside a conversion", literal.token)
            specifier = chr(data[position])
            position += 1
            if specifier in _FLOAT_CONVERSIONS:
                if length not in {"", "l", "L"}:
                    # C11 7.21.6.1: 'l' before a floating conversion has no
                    # effect, because the argument is a double either way.
                    self.error(
                        f"printf conversion %{length}{specifier} is not valid",
                        literal.token,
                    )
                if precision is None:
                    precision = 6
                if isinstance(precision, int) and precision > _MAXIMUM_PRECISION:
                    self.error(
                        f"printf precision {precision} is beyond the "
                        f"{_MAXIMUM_PRECISION} py2bin implements; the formatter "
                        "writes into a fixed frame buffer",
                        literal.token,
                    )
                if text:
                    segments.append(("text", bytes(text)))
                    text.clear()
                segments.append(
                    ("conversion", (specifier, DOUBLE, precision, flags, width))
                )
                continue
            if specifier not in _CONVERSIONS:
                self.error(
                    f"printf conversion %{length}{specifier} is not implemented; "
                    "py2bin emits the formatting itself and supports "
                    "%d %i %u %x %X %c %s %f %F %e %E %g %G and %% with the "
                    "h/hh/l/ll/z length modifiers, and a precision on the "
                    "floating conversions (no flags or field widths)",
                    literal.token,
                )
            if precision is not None:
                self.error(
                    f"a precision on %{specifier} is not implemented; py2bin "
                    "implements one only on the floating conversions",
                    literal.token,
                )
            if length == "L":
                self.error(
                    f"printf conversion %L{specifier} is not valid", literal.token
                )
            style, default = _CONVERSIONS[specifier]
            table = _LENGTHS.get(length)
            if table is None:
                self.error(
                    f"printf length modifier {length!r} is not implemented",
                    literal.token,
                )
            if length and specifier not in table:
                self.error(
                    f"printf conversion %{length}{specifier} is not valid",
                    literal.token,
                )
            ctype = table.get(specifier, default) if length else default
            if ctype is _WIDE_STRING:
                ctype = PointerType(wchar_for(self.target))
                style = "wide_string"
            elif ctype is _WIDE_CHAR:
                ctype = wchar_for(self.target)
            if text:
                segments.append(("text", bytes(text)))
                text.clear()
            segments.append(("conversion", (style, ctype, None, flags, width)))
        if text:
            segments.append(("text", bytes(text)))
        return segments

    #: The working variables the floating formatter needs. They are allocated
    #: once per function body and REUSED by every conversion in it: each one is
    #: live only inside the formatter's own straight-line code, and a program
    #: printing a dozen doubles would otherwise need a dozen copies of them.
    _FLOAT_SCRATCH = (
        "argument",
        "mode",
        # The field a conversion is padded to, and how: 0 pads with spaces on
        # the left, 1 with spaces on the right, 2 with zeros after the sign.
        # `positive` is the character a `+` or a space flag asks for in front
        # of a number that has no sign of its own, or 0 for neither.
        "field",
        "align",
        "positive",
        "given",
        "figures_asked",
        "upper",
        "back",
        "bits",
        "sign",
        "exponent",
        "mantissa",
        "significand",
        "scale",
        "power",
        "length",
        "index",
        "carry",
        "term",
        "repeats",
        "step",
        "cut",
        "guard",
        "sticky",
        "keep",
        "roundup",
        "surviving",
        "written",
        # Where the writer for a buffer writes: the `snprintf` call's own
        # buffer, room and count, handed over and the count handed back.
        "sink_buffer",
        "sink_limit",
        "sink_count",
        "field_back",
        "decimal_exponent",
        "count",
        "position",
        "digit",
        "form",
        "figures",
        "zero",
    )

    def float_buffers(self) -> tuple[int, int, dict[str, int]]:
        """The frame the floating formatter works in, allocated once."""

        if self.digit_slot is None:
            self.digit_slot = self.allocate(_DIGIT_BYTES)
            self.text_slot = self.allocate(_TEXT_BYTES)
            self.float_scratch = {
                # `allocate`, not `new_temp`: this is reached from whichever
                # statement first formats a float, and is then read by every
                # later one.
                name: self.allocate(8) for name in self._FLOAT_SCRATCH
            }
        assert self.text_slot is not None
        return self.digit_slot, self.text_slot, self.float_scratch

    def emit_floating(
        self,
        value: FloatExpression,
        style: str,
        precision: int,
        flags: str = "",
        width: int = 0,
    ) -> None:
        """Format one double for %f/%e/%g and write it.

        The formatter itself is emitted ONCE per function body and reached by a
        jump, because it is some hundreds of IR operations and a program that
        prints a table of numbers would otherwise carry a copy of it per
        conversion. The shape, precision and case are passed in slots, and a
        return identifier picks the site to jump back to -- a subroutine call
        built out of the jumps the IR has, since it has no indirect branch.
        """

        _digits, _text, scratch = self.float_buffers()
        if self.float_entry is None:
            self.emit_float_formatter()
        assert self.float_entry is not None
        kind = style.lower()
        self.emit(Store(scratch["argument"], FloatBits(value, 8)))
        self.emit(
            Store(scratch["mode"], IntConstant({"f": 0, "e": 1, "g": 2}[kind]))
        )
        if isinstance(precision, int):
            self.emit(Store(scratch["given"], IntConstant(precision)))
        else:
            self.emit_precision_given(precision, scratch)
        self.emit(Store(scratch["field"], _width_of(width)))
        self.emit(
            Store(
                scratch["align"],
                IntConstant(1 if "-" in flags else (2 if "0" in flags else 0)),
            )
        )
        if not isinstance(width, int):
            self.emit_field_given(scratch)
        self.emit(
            Store(
                scratch["positive"],
                IntConstant(43 if "+" in flags else (32 if " " in flags else 0)),
            )
        )
        # C reads a %g precision of zero as one significant digit.
        if isinstance(precision, int):
            self.emit(
                Store(scratch["figures_asked"], IntConstant(max(1, precision)))
            )
        else:
            asked = scratch["figures_asked"]
            self.emit(Store(asked, IntLoad(scratch["given"])))
            some = self.new_label("fp_figures_some")
            self.emit(
                JumpIfFalse(
                    IntCompare("lt", IntLoad(scratch["given"]), IntConstant(1)), some
                )
            )
            self.emit(Store(asked, IntConstant(1)))
            self.emit(Label(some))
        self.emit(
            Store(
                scratch["upper"],
                IntConstant(1 if style in {"F", "E", "G"} else 0),
            )
        )
        identifier = len(self.float_returns)
        back = self.new_label("fp_back")
        self.emit(Store(scratch["back"], IntConstant(identifier)))
        self.emit(Jump(self.float_entry))
        self.emit(Label(back))
        self.float_returns.append((identifier, back))
        self.emit_float_written(scratch)

    def emit_field_given(self, scratch) -> None:
        """A width handed over as an argument, settled into the formatter's slots.

        C11 7.21.6.1p5: a negative one is the `-` flag and the width without
        its sign. Stored as it was, the slot took the expression itself for a
        number. One wider than the formatter's frame stops the program, for
        the reason a precision does.
        """

        field = scratch["field"]
        positive = self.new_label("fp_field_positive")
        self.emit(
            JumpIfFalse(IntCompare("lt", IntLoad(field), IntConstant(0)), positive)
        )
        self.emit(Store(field, _binary("sub", IntConstant(0), IntLoad(field))))
        self.emit(Store(scratch["align"], IntConstant(1)))
        self.emit(Label(positive))
        within = self.new_label("fp_field_within")
        self.emit(
            JumpIfFalse(
                IntCompare("gt", IntLoad(field), IntConstant(_MAXIMUM_FIELD)), within
            )
        )
        self.emit(
            Write(
                (
                    f"py2bin: a printf field wider than {_MAXIMUM_FIELD} was "
                    "asked for at run time; the formatter builds its answer in "
                    "a frame that holds no more\n"
                ).encode(),
                2,
            )
        )
        self.emit(ExitValue(IntConstant(_ABORT_STATUS)))
        self.emit(Label(within))

    def emit_precision_given(self, precision: IntExpression, scratch) -> None:
        """A precision handed over as an argument, settled into the formatter's slot.

        C11 7.21.6.1p5: a negative one is taken as if none were given, which
        for these conversions is six. One past what the formatter's frame
        holds stops the program and says so - it was asked for at run time,
        so that is the only time it can be refused, and printing fewer digits
        than were asked for would be a different answer given in silence.
        """

        given = scratch["given"]
        self.emit(Store(given, precision))
        settled = self.new_label("fp_given_settled")
        self.emit(
            JumpIfFalse(IntCompare("lt", IntLoad(given), IntConstant(0)), settled)
        )
        self.emit(Store(given, IntConstant(6)))
        self.emit(Label(settled))
        within = self.new_label("fp_given_within")
        self.emit(
            JumpIfFalse(
                IntCompare("gt", IntLoad(given), IntConstant(_MAXIMUM_PRECISION)),
                within,
            )
        )
        self.emit(
            Write(
                (
                    f"py2bin: a printf precision of more than {_MAXIMUM_PRECISION} "
                    "was asked for at run time; the formatter builds its "
                    "answer in a frame that holds no more\n"
                ).encode(),
                2,
            )
        )
        self.emit(ExitValue(IntConstant(_ABORT_STATUS)))
        self.emit(Label(within))

    def emit_float_written(self, scratch: "dict[str, int]") -> None:
        """Write the text the formatter built to where this conversion goes.

        Through the writer for that place - standard output, standard error,
        or a buffer of the width this sink has - which is written out once per
        function and jumped into like the formatter. A buffer's slots are the
        call's own, so they are handed over in shared ones and the count taken
        back after: one writer serves every `snprintf` in the function.
        """

        if self.sink is not None:
            key: "tuple[str, int]" = ("sink", self.sink_width)
            buffer, limit, count = self.sink
            self.emit(Store(scratch["sink_buffer"], IntLoad(buffer)))
            self.emit(Store(scratch["sink_limit"], IntLoad(limit)))
            self.emit(Store(scratch["sink_count"], IntLoad(count)))
        else:
            key = ("fd", self.out_fd)
        if key not in self.float_writers:
            self.emit_float_writer(key)
        entry, _dispatch, returns = self.float_writers[key]
        identifier = len(returns)
        back = self.new_label("fp_written")
        self.emit(Store(scratch["field_back"], IntConstant(identifier)))
        self.emit(Jump(entry))
        self.emit(Label(back))
        returns.append((identifier, back))
        if self.sink is not None:
            self.emit(Store(count, IntLoad(scratch["sink_count"])))

    def emit_float_writer(self, key: "tuple[str, int]") -> None:
        """Emit the shared writer for one place a float may go, jumped over."""

        skip = self.new_label("fp_writer_skip")
        self.emit(Jump(skip))
        entry = self.new_label("fp_writer")
        dispatch = self.new_label("fp_writer_dispatch")
        self.emit(Label(entry))
        scratch = self.float_scratch
        held = (self.sink, self.out_fd, self.sink_width)
        try:
            if key[0] == "sink":
                self.sink = (
                    scratch["sink_buffer"], scratch["sink_limit"], scratch["sink_count"]
                )
                self.sink_width = key[1]
            else:
                self.sink = None
                self.out_fd = key[1]
            _digits, text_slot, _scratch = self.float_buffers()
            self.emit_float_field(SlotAddress(text_slot), scratch["written"])
        finally:
            self.sink, self.out_fd, self.sink_width = held
        # What the writer worked in outlives the statement that emitted it,
        # for the reason the formatter's does.
        self.reserved_slots = self.stack_slots
        self.emit(Jump(dispatch))
        self.emit(Label(skip))
        self.float_writers[key] = (entry, dispatch, [])

    def emit_float_dispatch(self) -> None:
        """Close a body's shared formatter by returning to each of its sites.

        This goes after the body's own exit or return, so nothing falls into
        it, and every path into the formatter set ``back`` to one of the
        identifiers below.
        """

        for _entry, written, returns in self.float_writers.values():
            if not returns:
                continue
            chosen = self.float_scratch["field_back"]
            self.emit(Label(written))
            for identifier, target in returns:
                self.emit(
                    JumpIfFalse(
                        IntCompare("ne", IntLoad(chosen), IntConstant(identifier)),
                        target,
                    )
                )
            self.emit(Jump(returns[-1][1]))
        if self.float_entry is None or not self.float_returns:
            return
        assert self.float_dispatch is not None
        back = self.float_scratch["back"]
        self.emit(Label(self.float_dispatch))
        for identifier, target in self.float_returns:
            self.emit(
                JumpIfFalse(
                    IntCompare("ne", IntLoad(back), IntConstant(identifier)),
                    target,
                )
            )
        # Unreachable: every site above stored one of those identifiers.
        self.emit(Jump(self.float_returns[-1][1]))

    def emit_float_formatter(self) -> None:
        """Emit the shared formatter, jumped over so it is only ever entered."""

        skip = self.new_label("fp_skip")
        self.emit(Jump(skip))
        self.float_entry = self.new_label("fp_formatter")
        self.float_dispatch = self.new_label("fp_dispatch")
        self.emit(Label(self.float_entry))
        self.float_formatter()
        # Everything the body just took has to outlive the statement emitting
        # it. The formatter is written out once and jumped into from every
        # conversion after it, but the slots inside it - the field padding's
        # `negative`, `extra` and `total`, and what `put_runtime` and
        # `pad_runtime` work in - were ordinary temporaries, reclaimed at the
        # end of whichever statement happened to be the first to format a
        # float. A later statement was then handed those slots for its own
        # arguments, and jumping into the formatter wrote over them: in
        # `printf("%.3f %.3f", x, y)` the first conversion clobbered `y`,
        # which printed as 0.000. Only sometimes, because it takes an earlier
        # conversion to shift the offsets far enough for the collision to
        # land on an argument rather than on nothing.
        self.reserved_slots = self.stack_slots
        self.emit(Jump(self.float_dispatch))
        self.emit(Label(skip))

    def float_formatter(self) -> None:
        """Format the double in the ``argument`` slot, with no library at all.

        The conversion is EXACT, not approximate. Every finite double is
        ``M * 2**E`` with M below 2**53, and every such number has a finite
        decimal expansion: for E >= 0 it is the integer ``M * 2**E``, and for
        E < 0 it is ``M * 5**-E`` scaled by ``10**E``. So the emitted code
        builds that expansion digit by digit in a base-10 array -- doubling it E
        times, or multiplying it by five -E times -- and then rounds the decimal
        digits themselves. No logarithm, no repeated division of the double, and
        no accumulated error: the digits printed are the digits the value has.

        The rounding is round-half-to-even ON THE EXACT VALUE, which is what
        C11 7.21.6.1p13 recommends and what makes %.0f of 0.5 print 0, of 1.5
        print 2, and of 2.5 print 2 again.

        The cost is a loop of up to 1074 multiplications over up to 767 digits
        for the smallest subnormals; a value near 1 needs a few dozen. That is
        the price of being exact without a bignum library, and it is paid only
        where a program actually prints a floating value.
        """

        digit_slot, text_slot, scratch = self.float_buffers()
        digits = SlotAddress(digit_slot)
        text = SlotAddress(text_slot)

        argument = scratch["argument"]
        mode = scratch["mode"]
        given = scratch["given"]
        significant = scratch["figures_asked"]
        uppercase = scratch["upper"]
        bits = scratch["bits"]
        sign = scratch["sign"]
        exponent = scratch["exponent"]
        mantissa = scratch["mantissa"]
        significand = scratch["significand"]
        scale = scratch["scale"]
        power = scratch["power"]
        length = scratch["length"]
        index = scratch["index"]
        carry = scratch["carry"]
        term = scratch["term"]
        repeats = scratch["repeats"]
        step = scratch["step"]
        cut = scratch["cut"]
        guard = scratch["guard"]
        sticky = scratch["sticky"]
        keep = scratch["keep"]
        roundup = scratch["roundup"]
        surviving = scratch["surviving"]
        written = scratch["written"]
        decimal_exponent = scratch["decimal_exponent"]
        count = scratch["count"]
        position = scratch["position"]
        digit = scratch["digit"]
        form = scratch["form"]
        figures = scratch["figures"]
        zero = scratch["zero"]

        def store(slot: int, expression: IntExpression) -> None:
            self.emit(Store(slot, expression))

        def label(name: str) -> str:
            return self.new_label(f"fp_{name}")

        def at(name: str) -> str:
            target = label(name)
            self.emit(Label(target))
            return target

        def put(character: IntExpression) -> None:
            """Append one byte to the output buffer."""

            self.emit(
                HeapStore(_binary("add", text, IntLoad(written)), character, 1)
            )
            store(written, _binary("add", IntLoad(written), IntConstant(1)))

        def put_word(data: bytes) -> None:
            """Append a word, lower-cased unless the conversion was uppercase.

            ASCII sets bit 5 on the lower-case letters, so one runtime OR turns
            the same constants into "inf"/"INF" and "nan"/"NAN".
            """

            fold = IntBinary(
                "mul",
                IntCompare("eq", IntLoad(uppercase), IntConstant(0)),
                IntConstant(0x20),
            )
            for byte in data:
                put(_binary("or", IntConstant(byte), fold))

        def unless(condition: IntExpression, target: str) -> None:
            """Jump to ``target`` when ``condition`` is false."""

            self.emit(JumpIfFalse(condition, target))

        def byte_at(where: IntExpression) -> IntExpression:
            return HeapLoad(where, 1, False)

        # --- take the value apart --------------------------------------
        store(bits, IntLoad(argument))
        store(sign, IntBinary("urshift", IntLoad(bits), IntConstant(63)))
        store(
            exponent,
            IntBinary(
                "and",
                IntBinary("urshift", IntLoad(bits), IntConstant(52)),
                IntConstant(0x7FF),
            ),
        )
        store(
            mantissa,
            IntBinary("and", IntLoad(bits), IntConstant((1 << 52) - 1)),
        )
        store(written, IntConstant(0))
        positive = label("positive")
        unless(IntLoad(sign), positive)
        put(IntConstant(0x2D))  # '-'
        self.emit(Label(positive))

        # Infinities and NaNs have no digits; C prints them as words.
        finite = label("finite")
        emit_text = label("emit")
        unless(IntCompare("eq", IntLoad(exponent), IntConstant(0x7FF)), finite)
        not_a_number = label("nan")
        unless(IntCompare("eq", IntLoad(mantissa), IntConstant(0)), not_a_number)
        put_word(b"INF")
        self.emit(Jump(emit_text))
        self.emit(Label(not_a_number))
        put_word(b"NAN")
        self.emit(Jump(emit_text))
        self.emit(Label(finite))

        # value == significand * 2**power, exactly.
        subnormal = label("subnormal")
        ready = label("ready")
        unless(IntLoad(exponent), subnormal)
        store(
            significand,
            IntBinary("add", IntLoad(mantissa), IntConstant(1 << 52)),
        )
        store(power, IntBinary("sub", IntLoad(exponent), IntConstant(1075)))
        self.emit(Jump(ready))
        self.emit(Label(subnormal))
        store(significand, IntLoad(mantissa))
        store(power, IntConstant(-1074))
        self.emit(Label(ready))

        # --- the exact decimal expansion -------------------------------
        # digits[0] is the LEAST significant digit, and the value is
        # sum(digits[i] * 10**i) * 10**-scale.
        store(zero, IntCompare("eq", IntLoad(significand), IntConstant(0)))
        store(length, IntConstant(0))
        split = at("split")
        split_end = label("split_end")
        unless(IntLoad(significand), split_end)
        self.emit(
            HeapStore(
                _binary("add", digits, IntLoad(length)),
                IntBinary("umod", IntLoad(significand), IntConstant(10)),
                1,
            )
        )
        store(length, _binary("add", IntLoad(length), IntConstant(1)))
        store(
            significand, IntBinary("udiv", IntLoad(significand), IntConstant(10))
        )
        self.emit(Jump(split))
        self.emit(Label(split_end))
        nonzero = label("nonzero")
        unless(IntCompare("eq", IntLoad(length), IntConstant(0)), nonzero)
        self.emit(HeapStore(digits, IntConstant(0), 1))
        store(length, IntConstant(1))
        self.emit(Label(nonzero))

        # A positive binary exponent doubles the integer; a negative one turns
        # 2**-n into 5**n over 10**n, which is where the scale comes from.
        nonnegative = label("nonnegative")
        scaled = label("scaled")
        # A zero has an exact expansion of 0 * 10**1074, but C gives it the
        # decimal exponent 0, so it takes no scaling at all -- which is also
        # what stops %e from printing "0.000000e-1074".
        store(scale, IntConstant(0))
        store(repeats, IntConstant(0))
        store(step, IntConstant(2))
        unless(IntCompare("eq", IntLoad(zero), IntConstant(0)), scaled)
        unless(IntCompare("lt", IntLoad(power), IntConstant(0)), nonnegative)
        store(step, IntConstant(5))
        store(repeats, IntUnary("neg", IntLoad(power)))
        store(scale, IntUnary("neg", IntLoad(power)))
        self.emit(Jump(scaled))
        self.emit(Label(nonnegative))
        store(step, IntConstant(2))
        store(repeats, IntLoad(power))
        store(scale, IntConstant(0))
        self.emit(Label(scaled))

        outer = at("scale")
        outer_end = label("scale_end")
        unless(IntLoad(repeats), outer_end)
        store(carry, IntConstant(0))
        store(index, IntConstant(0))
        inner = at("multiply")
        inner_end = label("multiply_end")
        unless(IntCompare("lt", IntLoad(index), IntLoad(length)), inner_end)
        store(
            term,
            IntBinary(
                "add",
                IntBinary(
                    "mul",
                    byte_at(_binary("add", digits, IntLoad(index))),
                    IntLoad(step),
                ),
                IntLoad(carry),
            ),
        )
        self.emit(
            HeapStore(
                _binary("add", digits, IntLoad(index)),
                IntBinary("umod", IntLoad(term), IntConstant(10)),
                1,
            )
        )
        store(carry, IntBinary("udiv", IntLoad(term), IntConstant(10)))
        store(index, _binary("add", IntLoad(index), IntConstant(1)))
        self.emit(Jump(inner))
        self.emit(Label(inner_end))
        spill = at("spill")
        spill_end = label("spill_end")
        unless(IntLoad(carry), spill_end)
        self.emit(
            HeapStore(
                _binary("add", digits, IntLoad(length)),
                IntBinary("umod", IntLoad(carry), IntConstant(10)),
                1,
            )
        )
        store(length, _binary("add", IntLoad(length), IntConstant(1)))
        store(carry, IntBinary("udiv", IntLoad(carry), IntConstant(10)))
        self.emit(Jump(spill))
        self.emit(Label(spill_end))
        store(repeats, _binary("sub", IntLoad(repeats), IntConstant(1)))
        self.emit(Jump(outer))
        self.emit(Label(outer_end))

        # --- round the decimal digits ----------------------------------
        # 'cut' is how many of the least significant digits are dropped. %f
        # keeps a fixed number of them after the point; %e and %g keep a fixed
        # number of significant digits.
        fixed_cut = label("fixed_cut")
        exponent_cut = label("exponent_cut")
        chose_cut = label("chose_cut")
        unless(IntCompare("eq", IntLoad(mode), IntConstant(0)), exponent_cut)
        self.emit(Label(fixed_cut))
        store(cut, _binary("sub", IntLoad(scale), IntLoad(given)))
        self.emit(Jump(chose_cut))
        self.emit(Label(exponent_cut))
        unless(IntCompare("eq", IntLoad(mode), IntConstant(1)), general_cut := label("general_cut"))
        store(
            cut,
            _binary(
                "sub",
                _binary("sub", IntLoad(length), IntLoad(given)),
                IntConstant(1),
            ),
        )
        self.emit(Jump(chose_cut))
        self.emit(Label(general_cut))
        store(cut, _binary("sub", IntLoad(length), IntLoad(significant)))
        self.emit(Label(chose_cut))
        exact = label("exact")
        unless(IntCompare("gt", IntLoad(cut), IntConstant(0)), exact)

        store(guard, IntConstant(0))
        have_guard = label("have_guard")
        unless(
            IntCompare(
                "lt", _binary("sub", IntLoad(cut), IntConstant(1)), IntLoad(length)
            ),
            have_guard,
        )
        store(
            guard,
            byte_at(
                _binary(
                    "add", digits, _binary("sub", IntLoad(cut), IntConstant(1))
                )
            ),
        )
        self.emit(Label(have_guard))

        # 'sticky' says whether anything below the guard digit was nonzero,
        # which is what separates an exact tie from a value just above one.
        store(sticky, IntConstant(0))
        store(index, IntConstant(0))
        tail = at("tail")
        tail_end = label("tail_end")
        unless(
            IntCompare(
                "lt", IntLoad(index), _binary("sub", IntLoad(cut), IntConstant(1))
            ),
            tail_end,
        )
        unless(IntCompare("lt", IntLoad(index), IntLoad(length)), tail_end)
        store(
            sticky,
            IntBinary(
                "or",
                IntLoad(sticky),
                IntCompare(
                    "ne",
                    byte_at(_binary("add", digits, IntLoad(index))),
                    IntConstant(0),
                ),
            ),
        )
        store(index, _binary("add", IntLoad(index), IntConstant(1)))
        self.emit(Jump(tail))
        self.emit(Label(tail_end))

        store(keep, IntConstant(0))
        have_keep = label("have_keep")
        unless(IntCompare("lt", IntLoad(cut), IntLoad(length)), have_keep)
        store(keep, byte_at(_binary("add", digits, IntLoad(cut))))
        self.emit(Label(have_keep))
        # Round half to even: up when the guard is above five, and on an exact
        # five only when something below it was set or the surviving digit is
        # odd.
        store(
            roundup,
            IntBinary(
                "or",
                IntCompare("gt", IntLoad(guard), IntConstant(5)),
                IntBinary(
                    "and",
                    IntCompare("eq", IntLoad(guard), IntConstant(5)),
                    IntBinary(
                        "or",
                        IntCompare("ne", IntLoad(sticky), IntConstant(0)),
                        IntBinary("and", IntLoad(keep), IntConstant(1)),
                    ),
                ),
            ),
        )

        store(surviving, _binary("sub", IntLoad(length), IntLoad(cut)))
        nonempty = label("nonempty")
        unless(IntCompare("lt", IntLoad(surviving), IntConstant(0)), nonempty)
        store(surviving, IntConstant(0))
        self.emit(Label(nonempty))
        store(index, IntConstant(0))
        shift = at("shift")
        shift_end = label("shift_end")
        unless(IntCompare("lt", IntLoad(index), IntLoad(surviving)), shift_end)
        self.emit(
            HeapStore(
                _binary("add", digits, IntLoad(index)),
                byte_at(
                    _binary(
                        "add", digits, _binary("add", IntLoad(index), IntLoad(cut))
                    )
                ),
                1,
            )
        )
        store(index, _binary("add", IntLoad(index), IntConstant(1)))
        self.emit(Jump(shift))
        self.emit(Label(shift_end))
        store(scale, _binary("sub", IntLoad(scale), IntLoad(cut)))
        store(length, IntLoad(surviving))
        survived = label("survived")
        unless(IntCompare("eq", IntLoad(length), IntConstant(0)), survived)
        self.emit(HeapStore(digits, IntConstant(0), 1))
        store(length, IntConstant(1))
        self.emit(Label(survived))

        rounded = label("rounded")
        unless(IntLoad(roundup), rounded)
        store(carry, IntConstant(1))
        store(index, IntConstant(0))
        bump = at("bump")
        bump_end = label("bump_end")
        unless(IntCompare("lt", IntLoad(index), IntLoad(length)), bump_end)
        unless(IntLoad(carry), bump_end)
        store(
            term,
            IntBinary(
                "add",
                byte_at(_binary("add", digits, IntLoad(index))),
                IntLoad(carry),
            ),
        )
        self.emit(
            HeapStore(
                _binary("add", digits, IntLoad(index)),
                IntBinary("umod", IntLoad(term), IntConstant(10)),
                1,
            )
        )
        store(carry, IntBinary("udiv", IntLoad(term), IntConstant(10)))
        store(index, _binary("add", IntLoad(index), IntConstant(1)))
        self.emit(Jump(bump))
        self.emit(Label(bump_end))
        settled = label("settled")
        unless(IntLoad(carry), settled)
        self.emit(
            HeapStore(_binary("add", digits, IntLoad(length)), IntLoad(carry), 1)
        )
        store(length, _binary("add", IntLoad(length), IntConstant(1)))
        self.emit(Label(settled))
        self.emit(Label(rounded))
        self.emit(Label(exact))

        # --- pick the shape and the number of fraction digits ----------
        store(
            decimal_exponent,
            _binary(
                "sub",
                _binary("sub", IntLoad(length), IntConstant(1)),
                IntLoad(scale),
            ),
        )
        chosen = label("chosen")
        general = label("general")
        unless(IntCompare("ne", IntLoad(mode), IntConstant(2)), general)
        # %f and %e keep the shape and precision they were written with.
        store(form, IntLoad(mode))
        store(figures, IntLoad(given))
        self.emit(Jump(chosen))
        self.emit(Label(general))
        # C11 7.21.6.1p8: %g uses %e when the exponent is below -4 or at least
        # the precision, and %f otherwise, then drops trailing zeros.
        fixed_form = label("fixed_form")
        unless(
            IntBinary(
                "or",
                IntCompare("lt", IntLoad(decimal_exponent), IntConstant(-4)),
                IntCompare("ge", IntLoad(decimal_exponent), IntLoad(significant)),
            ),
            fixed_form,
        )
        store(form, IntConstant(1))
        store(figures, _binary("sub", IntLoad(significant), IntConstant(1)))
        self.emit(Jump(chosen))
        self.emit(Label(fixed_form))
        store(form, IntConstant(0))
        store(
            figures,
            _binary(
                "sub",
                _binary("sub", IntLoad(significant), IntConstant(1)),
                IntLoad(decimal_exponent),
            ),
        )
        self.emit(Label(chosen))

        def fraction(index_of: object) -> None:
            """Emit '.' and the fraction digits, reading 0 outside the array."""

            done = label("fraction_done")
            unless(IntCompare("gt", IntLoad(figures), IntConstant(0)), done)
            put(IntConstant(0x2E))  # '.'
            store(count, IntConstant(1))
            top = at("fraction")
            stop = label("fraction_end")
            unless(IntCompare("le", IntLoad(count), IntLoad(figures)), stop)
            store(position, index_of())
            store(digit, IntConstant(0))
            outside = label("outside")
            unless(IntCompare("ge", IntLoad(position), IntConstant(0)), outside)
            unless(IntCompare("lt", IntLoad(position), IntLoad(length)), outside)
            store(digit, byte_at(_binary("add", digits, IntLoad(position))))
            self.emit(Label(outside))
            put(_binary("add", IntLoad(digit), IntConstant(48)))
            store(count, _binary("add", IntLoad(count), IntConstant(1)))
            self.emit(Jump(top))
            self.emit(Label(stop))
            self.emit(Label(done))

        exponential = label("exponential")
        after = label("after_mantissa")
        unless(IntCompare("eq", IntLoad(form), IntConstant(0)), exponential)
        # Fixed form: digits at or above the point, then the fraction.
        empty = label("no_integer")
        integer_done = label("integer_done")
        unless(
            IntCompare(
                "ge",
                _binary("sub", IntLoad(length), IntConstant(1)),
                IntLoad(scale),
            ),
            empty,
        )
        store(index, _binary("sub", IntLoad(length), IntConstant(1)))
        walk = at("integer")
        walk_end = label("integer_end")
        unless(IntCompare("ge", IntLoad(index), IntLoad(scale)), walk_end)
        put(
            _binary(
                "add",
                byte_at(_binary("add", digits, IntLoad(index))),
                IntConstant(48),
            )
        )
        store(index, _binary("sub", IntLoad(index), IntConstant(1)))
        self.emit(Jump(walk))
        self.emit(Label(walk_end))
        self.emit(Jump(integer_done))
        self.emit(Label(empty))
        put(IntConstant(48))  # a value below one still shows its leading '0'
        self.emit(Label(integer_done))
        fraction(lambda: _binary("sub", IntLoad(scale), IntLoad(count)))
        self.emit(Jump(after))
        self.emit(Label(exponential))
        put(
            _binary(
                "add",
                byte_at(
                    _binary(
                        "add", digits, _binary("sub", IntLoad(length), IntConstant(1))
                    )
                ),
                IntConstant(48),
            )
        )
        fraction(
            lambda: _binary(
                "sub",
                _binary("sub", IntLoad(length), IntConstant(1)),
                IntLoad(count),
            )
        )
        self.emit(Label(after))

        # %g drops the trailing zeros, and the point when nothing follows
        # it. There is always a digit before the point, so this cannot run
        # off the front of the buffer.
        kept = label("kept")
        unless(IntCompare("eq", IntLoad(mode), IntConstant(2)), kept)
        unless(IntCompare("gt", IntLoad(figures), IntConstant(0)), kept)
        zeros = at("zeros")
        zeros_end = label("zeros_end")
        unless(
            IntCompare(
                "eq",
                byte_at(
                    _binary(
                        "add", text, _binary("sub", IntLoad(written), IntConstant(1))
                    )
                ),
                IntConstant(48),
            ),
            zeros_end,
        )
        store(written, _binary("sub", IntLoad(written), IntConstant(1)))
        self.emit(Jump(zeros))
        self.emit(Label(zeros_end))
        point = label("point")
        unless(
            IntCompare(
                "eq",
                byte_at(
                    _binary(
                        "add", text, _binary("sub", IntLoad(written), IntConstant(1))
                    )
                ),
                IntConstant(0x2E),
            ),
            point,
        )
        store(written, _binary("sub", IntLoad(written), IntConstant(1)))
        self.emit(Label(point))
        self.emit(Label(kept))

        # The exponent suffix, on the exponential form only. C requires at
        # least two digits, and a double never needs more than three.
        plain = label("plain")
        unless(IntLoad(form), plain)
        put_word(b"E")  # 'E' or 'e', by the conversion's case
        above = label("above")
        signed_done = label("exponent_signed")
        unless(
            IntCompare("lt", IntLoad(decimal_exponent), IntConstant(0)), above
        )
        put(IntConstant(0x2D))  # '-'
        store(count, IntUnary("neg", IntLoad(decimal_exponent)))
        self.emit(Jump(signed_done))
        self.emit(Label(above))
        put(IntConstant(0x2B))  # '+'
        store(count, IntLoad(decimal_exponent))
        self.emit(Label(signed_done))
        two_digits = label("two_digits")
        unless(IntCompare("ge", IntLoad(count), IntConstant(100)), two_digits)
        put(
            _binary(
                "add",
                IntBinary("udiv", IntLoad(count), IntConstant(100)),
                IntConstant(48),
            )
        )
        store(count, IntBinary("umod", IntLoad(count), IntConstant(100)))
        self.emit(Label(two_digits))
        put(
            _binary(
                "add",
                IntBinary("udiv", IntLoad(count), IntConstant(10)),
                IntConstant(48),
            )
        )
        put(
            _binary(
                "add",
                IntBinary("umod", IntLoad(count), IntConstant(10)),
                IntConstant(48),
            )
        )
        self.emit(Label(plain))

        self.emit(Label(emit_text))
        # The text is written out at each call site, after the jump back, and
        # not here: where it goes - standard output, standard error, or the
        # buffer one `snprintf` was handed - is the site's, and code written
        # here once was written for the first site only. Every later float in
        # the same function went to that site's buffer and its count: in
        # `snprintf(b, n, "%g", x); printf("%g", y);` the `y` was never seen.

    def emit_float_field(self, text: IntExpression, written: int) -> None:
        """Write the formatted number, with the sign and padding it was given.

        Three shapes of padding, and the zero-padded one is why this is not
        simply a run of spaces: `%08.2f` of -3.14 is `-0003.14`, so the sign
        goes first and the zeros between it and the digits. A `+` or a space
        flag puts a character in front of a number the formatter wrote none
        for, which is one more column the field has to hold.
        """

        scratch = self.float_scratch
        field, align = scratch["field"], scratch["align"]
        positive = scratch["positive"]

        # Whether the text already begins with a sign, and whether a flag
        # asks for one it does not have.
        negative = self.new_temp()
        self.emit(
            Store(negative, IntCompare("eq", HeapLoad(text, 1), IntConstant(45)))
        )
        extra = self.new_temp()
        self.emit(
            Store(
                extra,
                _binary(
                    "and",
                    IntCompare("ne", IntLoad(positive), IntConstant(0)),
                    IntCompare("eq", IntLoad(negative), IntConstant(0)),
                ),
            )
        )
        total = self.new_temp()
        self.emit(Store(total, _binary("add", IntLoad(written), IntLoad(extra))))
        wanted = _binary("sub", IntLoad(field), IntLoad(total))

        def write_flag() -> None:
            """The `+` or space, where the number carries no sign of its own."""

            skip = self.new_label("fp_no_flag")
            self.emit(JumpIfFalse(IntLoad(extra), skip))
            self.pad_runtime(IntConstant(1), IntLoad(positive))
            self.emit(Label(skip))

        plain = self.new_label("fp_no_field")
        left = self.new_label("fp_left")
        zeros = self.new_label("fp_zeros")
        done = self.new_label("fp_field_done")
        self.emit(
            JumpIfFalse(IntCompare("gt", IntLoad(field), IntLoad(total)), plain)
        )
        onward = self.new_label("fp_not_left")
        self.emit(JumpIfFalse(IntCompare("eq", IntLoad(align), IntConstant(1)), onward))
        self.emit(Jump(left))
        self.emit(Label(onward))
        after = self.new_label("fp_not_zero")
        self.emit(JumpIfFalse(IntCompare("eq", IntLoad(align), IntConstant(2)), after))
        # `inf` and `nan` are filled with blanks whatever the flag says. Every
        # number ends in a digit or a point, and those two end in a letter.
        last = HeapLoad(_binary("add", text, _binary("sub", IntLoad(written), IntConstant(1))), 1)
        self.emit(JumpIfFalse(IntCompare("lt", last, IntConstant(65)), after))
        self.emit(Jump(zeros))
        self.emit(Label(after))
        # Right-aligned with spaces, which is what a bare width means.
        self.pad_runtime(wanted, IntConstant(32))
        write_flag()
        self.put_runtime(text, IntLoad(written))
        self.emit(Jump(done))

        self.emit(Label(left))
        write_flag()
        self.put_runtime(text, IntLoad(written))
        self.pad_runtime(wanted, IntConstant(32))
        self.emit(Jump(done))

        self.emit(Label(zeros))
        write_flag()
        bare = self.new_label("fp_zero_bare")
        self.emit(JumpIfFalse(IntLoad(negative), bare))
        self.put_runtime(text, IntConstant(1))
        self.pad_runtime(wanted, IntConstant(48))
        self.put_runtime(
            _binary("add", text, IntConstant(1)),
            _binary("sub", IntLoad(written), IntConstant(1)),
        )
        self.emit(Jump(done))
        self.emit(Label(bare))
        self.pad_runtime(wanted, IntConstant(48))
        self.put_runtime(text, IntLoad(written))
        self.emit(Jump(done))

        self.emit(Label(plain))
        write_flag()
        self.put_runtime(text, IntLoad(written))
        self.emit(Label(done))

    def pad_runtime(self, count: IntExpression, character: IntExpression) -> None:
        """Write `count` copies of a character, where the count is not known."""

        base = SlotAddress(self.print_buffer())
        left = self.new_temp()
        self.emit(Store(left, count))
        self.emit(HeapStore(base, character, 1))
        top = self.new_label("pad_run")
        end = self.new_label("pad_run_end")
        self.emit(Label(top))
        self.emit(JumpIfFalse(IntCompare("gt", IntLoad(left), IntConstant(0)), end))
        self.put_runtime(base, IntConstant(1))
        self.emit(Store(left, _binary("sub", IntLoad(left), IntConstant(1))))
        self.emit(Jump(top))
        self.emit(Label(end))

    def emit_character(
        self, expression: IntExpression, flags: str = "", width: object = 0
    ) -> None:
        base = SlotAddress(self.print_buffer())
        if not isinstance(width, int):
            # The character is stored after the padding and not before it:
            # `pad_runtime` writes its own character into the same first byte
            # of this buffer, so a character put there first is padded over.
            held = self.materialize(expression)
            if "-" not in flags:
                self.pad_runtime(
                    _binary("sub", width, IntConstant(1)), IntConstant(32)
                )
            self.emit(HeapStore(base, held, 1))
            self.put_runtime(base, IntConstant(1))
            if "-" in flags:
                self.pad_runtime(
                    _binary("sub", width, IntConstant(1)), IntConstant(32)
                )
            else:
                self.pad_runtime(
                    _binary("sub", _negated(width), IntConstant(1)), IntConstant(32)
                )
            return
        self.emit(HeapStore(base, expression, 1))
        if width > 1 and "-" not in flags:
            self.put(b" " * (width - 1))
        self.put_runtime(base, IntConstant(1))
        if width > 1 and "-" in flags:
            self.put(b" " * (width - 1))

    def emit_string(
        self,
        pointer: IntExpression,
        flags: str = "",
        width: object = 0,
        read: int = 1,
    ) -> None:
        """Write a string out. `read` is how wide one of its characters is."""

        pointer_slot = self.new_temp()
        length_slot = self.new_temp()
        self.emit(Store(pointer_slot, pointer))
        self.emit(Store(length_slot, IntConstant(0)))
        top = self.new_label("strlen")
        end = self.new_label("strlen_end")
        self.emit(Label(top))
        self.emit(
            JumpIfFalse(
                HeapLoad(
                    _binary(
                        "add",
                        IntLoad(pointer_slot),
                        _binary("mul", IntLoad(length_slot), IntConstant(read)),
                    ),
                    read,
                ),
                end,
            )
        )
        self.emit(
            Store(length_slot, _binary("add", IntLoad(length_slot), IntConstant(1)))
        )
        self.emit(Jump(top))
        self.emit(Label(end))
        if width and "-" not in flags:
            self.pad_forward(width, IntLoad(length_slot))
        self.put_runtime(IntLoad(pointer_slot), IntLoad(length_slot), read)
        if width and "-" in flags:
            self.pad_forward(width, IntLoad(length_slot))
        elif not isinstance(width, int):
            self.pad_forward(_negated(width), IntLoad(length_slot))

    def emit_sign(
        self,
        buffer: IntExpression,
        index_slot: int,
        negative_slot: int,
        flags: str,
    ) -> None:
        """Put `-`, or the `+`/space a flag asked for, in front of the digits."""

        done = self.new_label("no_sign")
        if "+" in flags or " " in flags:
            # Always one character, so there is no branch about whether to
            # write one - only about which.
            self.emit(
                Store(index_slot, _binary("sub", IntLoad(index_slot), IntConstant(1)))
            )
            positive = 43 if "+" in flags else 32
            self.emit(
                HeapStore(
                    _binary("add", buffer, IntLoad(index_slot)),
                    _binary(
                        "add",
                        IntConstant(positive),
                        _binary(
                            "mul", IntLoad(negative_slot), IntConstant(45 - positive)
                        ),
                    ),
                    1,
                )
            )
            return
        self.emit(JumpIfFalse(IntLoad(negative_slot), done))
        self.emit(
            Store(index_slot, _binary("sub", IntLoad(index_slot), IntConstant(1)))
        )
        self.emit(
            HeapStore(
                _binary("add", buffer, IntLoad(index_slot)), IntConstant(45), 1
            )
        )
        self.emit(Label(done))

    def pad_back(
        self,
        buffer: IntExpression,
        index_slot: int,
        width: int,
        character: int,
        signed: bool,
        negative_slot: "int | None",
    ) -> None:
        """Fill backwards from the digits until the field is `width` wide.

        Backwards because that is where the buffer has room: the number was
        built from the end, so what goes in front of it goes in front of the
        index, which is exactly where padding belongs.
        """

        room = width
        if signed and negative_slot is not None:
            # A `-` still to be written takes one of the field's columns.
            room_slot = self.new_temp()
            self.emit(
                Store(
                    room_slot,
                    _binary("sub", IntConstant(width), IntLoad(negative_slot)),
                )
            )
            wanted: IntExpression = IntLoad(room_slot)
        else:
            wanted = IntConstant(room)
        top = self.new_label("pad")
        end = self.new_label("pad_end")
        self.emit(Label(top))
        self.emit(
            JumpIfFalse(
                IntCompare(
                    "lt",
                    _binary(
                        "sub", IntConstant(self._BUFFER_BYTES), IntLoad(index_slot)
                    ),
                    wanted,
                ),
                end,
            )
        )
        self.emit(
            Store(index_slot, _binary("sub", IntLoad(index_slot), IntConstant(1)))
        )
        self.emit(
            HeapStore(
                _binary("add", buffer, IntLoad(index_slot)),
                IntConstant(character),
                1,
            )
        )
        self.emit(Jump(top))
        self.emit(Label(end))

    def pad_forward(self, width: object, written: IntExpression) -> None:
        """Write spaces after what was emitted, for a left-aligned field."""

        left = self.new_temp()
        self.emit(Store(left, _binary("sub", _width_of(width), written)))
        top = self.new_label("pad_right")
        end = self.new_label("pad_right_end")
        self.emit(Label(top))
        self.emit(
            JumpIfFalse(IntCompare("gt", IntLoad(left), IntConstant(0)), end)
        )
        self.put(b" ")
        self.emit(Store(left, _binary("sub", IntLoad(left), IntConstant(1))))
        self.emit(Jump(top))
        self.emit(Label(end))

    def emit_number(
        self,
        expression: IntExpression,
        *,
        signed: bool,
        base: int,
        upper: bool,
        flags: str = "",
        width: int = 0,
    ) -> None:
        """Format one integer into the scratch buffer and write it to stdout.

        Digits are produced least-significant first into the end of a 32-byte
        frame buffer, which is why the index walks backwards; 20 digits plus a
        sign is the widest a 64-bit value can be.
        """

        buffer = SlotAddress(self.print_buffer())
        value_slot = self.new_temp()
        index_slot = self.new_temp()
        negative_slot = self.new_temp()
        self.emit(Store(value_slot, expression))
        if signed:
            self.emit(
                Store(
                    negative_slot,
                    IntCompare("lt", IntLoad(value_slot), IntConstant(0)),
                )
            )
            # |v| without a branch, and correct for the most negative value,
            # whose magnitude is not representable as a signed 64-bit integer:
            # (v ^ (v>>63)) - (v>>63) leaves the 0x8000... bit pattern alone,
            # which is exactly 2**63 read as unsigned.
            sign = IntBinary("rshift", IntLoad(value_slot), IntConstant(63))
            self.emit(
                Store(
                    value_slot,
                    IntBinary("sub", IntBinary("xor", IntLoad(value_slot), sign), sign),
                )
            )
        self.emit(Store(index_slot, IntConstant(self._BUFFER_BYTES)))
        digit_slot = self.new_temp()
        top = self.new_label("digits")
        self.emit(Label(top))
        self.emit(
            Store(index_slot, _binary("sub", IntLoad(index_slot), IntConstant(1)))
        )
        self.emit(
            Store(
                digit_slot,
                IntBinary("umod", IntLoad(value_slot), IntConstant(base)),
            )
        )
        character = _binary("add", IntLoad(digit_slot), IntConstant(48))
        if base == 16:
            # 'a'-'0'-10 == 39, 'A'-'0'-10 == 7; the compare yields 1 or 0.
            character = _binary(
                "add",
                character,
                _binary(
                    "mul",
                    IntCompare("gt", IntLoad(digit_slot), IntConstant(9)),
                    IntConstant(7 if upper else 39),
                ),
            )
        self.emit(
            HeapStore(
                _binary("add", buffer, IntLoad(index_slot)), character, 1
            )
        )
        self.emit(
            Store(
                value_slot,
                IntBinary("udiv", IntLoad(value_slot), IntConstant(base)),
            )
        )
        self.emit(
            JumpIfFalse(
                IntCompare("eq", IntLoad(value_slot), IntConstant(0)), top
            )
        )
        # Zero padding goes between the sign and the digits, which is why it
        # is written before the sign and space padding after it.
        given = not isinstance(width, int)
        if width and not given and "0" in flags and "-" not in flags:
            room = width - (1 if signed and ("+" in flags or " " in flags) else 0)
            self.pad_back(buffer, index_slot, room, 48, signed, negative_slot)
        if signed:
            self.emit_sign(buffer, index_slot, negative_slot, flags)
        if width and not given and ("0" not in flags or "-" in flags):
            if "-" not in flags:
                self.pad_back(buffer, index_slot, width, 32, False, None)
        written = _binary(
            "sub", IntConstant(self._BUFFER_BYTES), IntLoad(index_slot)
        )
        if given and "-" not in flags:
            # In front of the digits and into the output rather than into the
            # buffer. The buffer is a fixed frame filled backwards, so a count
            # that is not known while compiling has no bound that can be
            # checked against it - and the output has no bound to check.
            length = self.new_temp()
            self.emit(Store(length, written))
            self.pad_runtime(
                _binary("sub", _width_of(width), IntLoad(length)), IntConstant(32)
            )
            written = IntLoad(length)
            self.put_runtime(_binary("add", buffer, IntLoad(index_slot)), written)
            # And the other side, for a width that came over negative.
            self.pad_forward(_negated(width), IntLoad(length))
            return
        self.put_runtime(_binary("add", buffer, IntLoad(index_slot)), written)
        if width and "-" in flags:
            self.pad_forward(
                width,
                _binary("sub", IntConstant(self._BUFFER_BYTES), IntLoad(index_slot)),
            )

    # --- entry point ---

    def compile(self) -> Module:
        main = self.unit.functions.get("main")
        if main is None:
            raise CCompileError(
                self.filename, 1, 1, "this translation unit has no int main(void)"
            )
        if main.result != INT or len(main.parameters) not in (0, 2):
            self.error(
                "the entry point must have the form int main(void) or "
                "int main(int argc, char **argv)",
                main.token,
            )
        if main.body is None:
            self.error(
                "main() is declared but never defined in this translation unit",
                main.token,
            )
        self.scopes.append({})
        # `int main(int argc, char **argv)`: the count and the vector, read
        # where the kernel or the loader left them before anything else runs.
        # Refused where nothing leaves them: a Windows program is started with
        # neither, and reads its command line from the system as one string.
        captured = None
        if main.parameters:
            (count_type, count_name), (vector_type, vector_name) = main.parameters
            if not (
                is_integer(count_type)
                and isinstance(vector_type, PointerType)
                and isinstance(vector_type.target, PointerType)
                and _is_character(vector_type.target.target)
            ):
                self.error(
                    "the entry point must have the form int main(void) or "
                    "int main(int argc, char **argv)",
                    main.token,
                )
            if self.target.startswith("windows-"):
                self.error(
                    "main(int argc, char **argv) on Windows is not implemented: "
                    "a Windows program is not handed its arguments at entry, and "
                    "reads its command line from the system as one string",
                    main.token,
                )
            count = self.declare(count_name, count_type, main.token)
            vector = self.declare(vector_name, vector_type, main.token)
            captured = EntryArguments(count.slot, vector.slot)
        # Before main's first statement: C11 5.1.2p1 gives every object with
        # static storage duration its initial value before the program starts.
        self.declare_globals()
        context = FunctionContext(
            main, None, self.new_label("return_main"), True,
            entry=len(self.operations),
        )
        self.functions.append(context)
        self.active.append("main")
        self.block(main.body)
        self.active.pop()
        self.functions.pop()
        self.clear_sites(context)
        self.check_labels(context)
        self.emit(Label(context.return_label))
        # C99: falling off the end of main returns 0.
        self.run_at_exit(main.token)
        self.emit(Exit(0))
        # After the exit, so nothing can fall into it.
        self.emit_float_dispatch()
        self.scopes.pop()
        if captured is not None:
            # First of all: anything before it may have overwritten what it
            # reads. Placed last, so nothing put at the front later moves it.
            self.operations.insert(0, captured)
        return Module(
            self.operations,
            self.peak_slots,
            list(self.lowered.values()),
            static_bytes=self.static_bytes,
            register_homes="main" not in self.sets_a_jump,
        )


def _is_character(ctype: CType) -> bool:
    return ctype in {CHAR, SCHAR, UCHAR}


def _string_fits(literal: "StringLiteral", element: CType, target: str) -> bool:
    """Whether this literal may initialise an array of that element type.

    A plain literal goes in a character array; a wide one goes in an array of
    the type its prefix names. Anything else is a mistake C reports and this
    reports too, rather than filling the array with the wrong width.
    """

    if isinstance(literal.data, bytes):
        return _is_character(element)
    return element == literal.element_for(target)


def _can_be_called(held: object) -> bool:
    """Whether what a name is bound to could be the callee of a call.

    A pointer to a function can; so can a function type, which decays to
    one. Anything else - an int holding a socket, a struct - cannot, and a
    call written on it means something else was meant.
    """

    ctype = getattr(held, "ctype", None)
    if isinstance(ctype, PointerType) and isinstance(ctype.target, FunctionType):
        return True
    return isinstance(ctype, FunctionType)


def compile_c_to_ir(
    source: str,
    filename: str,
    target: str,
    *,
    include_dirs: tuple[str, ...] = (),
    defines: tuple[str, ...] = (),
    libraries: tuple[str, ...] = (),
    cplusplus: bool = False,
) -> Module:
    """Compile C source text to a py2bin native IR module.

    ``include_dirs`` is the ``-I`` search path the preprocessor uses, and
    ``defines`` the ``-D`` macros (``NAME`` or ``NAME=value``) it starts with.

    ``cplusplus`` says this text is C the C++ translator wrote rather than C
    somebody wrote. It changes nothing about the language; it is how the
    preprocessor knows that the pack the classes were laid out with was read
    out of the C++ before any macro was replaced, and so that a pack reaching
    it from a `_Pragma` is one those classes never saw.

    ``libraries`` names the shared libraries a function this program calls but
    never defines may be found in - what a build with a linker would name as
    an import library. py2bin knows the library behind every function it
    vets; it cannot know the one behind a component somebody else shipped, so
    the program says.
    """

    # Imported here rather than at the top because the preprocessor is written
    # in terms of this module's tokens and lexer, and would otherwise close an
    # import cycle.
    from .c_preprocessor import preprocess

    tokens = preprocess(
        source,
        filename,
        target=target,
        include_dirs=include_dirs,
        defines=defines,
        cplusplus=cplusplus,
    )
    parser = Parser(tokens, filename, target)
    parser.libraries = _libraries_named(libraries)
    unit = parser.translation_unit()
    module = Lowerer(unit, filename, target, cplusplus=cplusplus).compile()
    module.symbol_libraries = dict(parser.symbol_libraries)
    return module


def _library_spelling(target: str) -> str:
    """How `--library` names a shared library for this target: the string
    the loader is handed, spelled the way that loader reads it.

    Windows looks a DLL up by its file name, beside the program first. dyld
    loads an LC_LOAD_DYLIB path as written, so the name to give is the
    library's install path - what `otool -D` prints for it. ld.so reads a
    soname, `libcrypto.so.3` rather than `libcrypto.so`. Told `NAME.dll`,
    a Mac had nothing to go on.
    """

    system = target.partition("-")[0]
    if system == "windows":
        return "NAME.dll"
    if system == "darwin":
        return "/path/to/libNAME.dylib (its install path, as otool -D prints it)"
    return "libNAME.so.N (its soname)"


def _not_loadable_on(library: str, target: str) -> "str | None":
    """Why this target's loader could not load a library so named, or None.

    A `.dll` is a PE image, and dyld and ld.so load neither; a `.dylib` is a
    Mach-O one, and ld.so does not load it. A suffix says less elsewhere - a
    Windows DLL may be called anything, and `.so` on a Mac is a Mach-O
    extension module as often as not - so only the two certain cases.
    """

    system = target.partition("-")[0]
    lowered = library.lower()
    if lowered.endswith(".dll") and system != "windows":
        return (
            f"a Windows DLL, and this build is for {target}; name the library "
            f"this machine's loader reads - --library {_library_spelling(target)}"
        )
    if lowered.endswith(".dylib") and system == "linux":
        return (
            f"a macOS dylib, and this build is for {target}; name the library "
            f"ld.so reads - --library {_library_spelling(target)}"
        )
    return None


def _libraries_named(
    libraries: "tuple[str, ...]",
) -> "list[tuple[str, frozenset[str]]]":
    """Read `--library` into (library, the symbols it is claimed for).

    `NAME` claims every function the program declares and never defines;
    `NAME:one,two` claims exactly those. The second form is what a program
    calling into two components needs, and the first is what almost every
    program needs.
    """

    found: "list[tuple[str, frozenset[str]]]" = []
    for spelled in libraries:
        library, _colon, named = spelled.partition(":")
        found.append(
            (
                library.strip(),
                frozenset(
                    one.strip() for one in named.split(",") if one.strip()
                ),
            )
        )
    return found
