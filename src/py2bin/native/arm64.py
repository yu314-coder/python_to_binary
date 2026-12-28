from __future__ import annotations

import struct
import threading
from dataclasses import dataclass, field

from .ir import (
    BitsFloat,
    Call,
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
    Function,
    FunctionAddress,
    GlobalAddress,
    HeapAlloc,
    HeapInit,
    HeapLoad,
    HeapStore,
    AtomicAdd,
    AtomicCompare,
    AtomicSwap,
    IntBinary,
    IntCompare,
    IntConstant,
    IndirectCall,
    IntExpression,
    IntLoad,
    IntToFloat,
    IntUnary,
    is_float_expression,
    Jump,
    JumpIfFalse,
    Label,
    Module,
    Return,
    SlotAddress,
    StackPointer,
    SetStackPointer,
    SetJump,
    LongJump,
    Store,
    Write,
    WriteRuntime,
    FileCall,
    EntryArguments,
    check_stack_slots,
)


# Load/store encodings keyed by (bytes, signed). The load column widens the
# value into X0 exactly as C's integer conversions require; the store column
# writes only the low bytes and leaves the rest of the object alone.
_ARM64_LOADS = {
    (8, False): 0xF9400000,  # ldr   x0, [x0]
    (8, True): 0xF9400000,
    (4, False): 0xB9400000,  # ldr   w0, [x0]   (zero-extends into x0)
    (4, True): 0xB9800000,  # ldrsw x0, [x0]
    (2, False): 0x79400000,  # ldrh  w0, [x0]
    (2, True): 0x79800000,  # ldrsh x0, [x0]
    (1, False): 0x39400000,  # ldrb  w0, [x0]
    (1, True): 0x39800000,  # ldrsb x0, [x0]
}
def _narrowed(words: "list[int]", size: int) -> "list[int]":
    """An exclusive pair's words, on a word of `size` bytes and not eight.

    How wide a load or a store of the pair is, is the top two bits of it;
    the rest of the instruction is the same.
    """

    width = {8: 3, 4: 2, 2: 1, 1: 0}[size] << 30
    return [
        (one & 0x3FFFFFFF) | width
        if one & 0x3F20FC00 == 0x0800FC00 or one & 0x3F60FC00 == 0x0840FC00
        else one
        for one in words
    ]


def _atomic_compare_words(size: int = 8) -> "list[int]":
    """Put x1 at x0 where x5 is what it holds, leaving what was there in x0.

    What is loaded comes with nothing above it, so what it is compared with
    is cut to the same width first.
    """

    return [
        {8: 0xAA0503E5, 4: 0x2A0503E5, 2: 0x53003CA5, 1: 0x53001CA5}[size],
        # ^ mov x5,x5 / mov w5,w5 / uxth w5,w5 / uxtb w5,w5
        *_narrowed([0xC85FFC02], size),  # ldaxr x2, [x0]
        0xEB05005F,  # cmp   x2, x5
        0x54000061,  # b.ne  +3 instructions - past the retry
        *_narrowed([0xC804FC01], size),  # stlxr w4, x1, [x0]
        0x35FFFF84,  # cbnz  w4, -4 instructions - back to the ldaxr
        0xAA0203E0,  # mov   x0, x2  - what was there before
    ]


def _atomic_swap_words(size: int = 8) -> "list[int]":
    """Put x1 in the word at x0, leaving what was there in x0.

    The same exclusive pair as the add, without the add: nothing is read to
    compute the new value, so the load is only there to take the mark that
    the store checks. Checked against an assembler by the same test.
    """

    return _narrowed([
        0xC85FFC02,  # ldaxr x2, [x0]
        0xC804FC01,  # stlxr w4, x1, [x0]
        0x35FFFFC4,  # cbnz  w4, -2 instructions - back to the ldaxr
        0xAA0203E0,  # mov   x0, x2  - what was there before
    ], size)


def _atomic_add_words(size: int = 8) -> "list[int]":
    """Add x1 to the word at x0, leaving what was there in x0.

    Written as the exclusive pair rather than as `ldaddal`, which is an
    ARMv8.1 instruction: the pair is in the baseline, so this runs on every
    ARM64 machine py2bin targets and not only on recent ones.

    The loop is what makes it one step. `ldaxr` marks the address, `stlxr`
    writes only if nothing has touched it since and says so in w4, and if
    something has the whole thing is tried again.

    The acquiring and releasing forms rather than the plain ones, so what a
    thread wrote before it published a value is visible to whoever reads that
    value after. ARM64 does not order stores on its own, and the allocator
    below relies on exactly that ordering when one thread maps the arena and
    another waits for it.

    The five words are checked against an assembler by
    `tests/test_atomic_encoding.py`, because they were hand-written and the
    branch offset was wrong: it read back five instructions rather than
    three, which is only reachable when two threads actually collide, so
    every test that did not collide passed.
    """

    return _narrowed([
        0xC85FFC02,  # ldaxr x2, [x0]
        0x8B010043,  # add   x3, x2, x1
        0xC804FC03,  # stlxr w4, x3, [x0]
        0x35FFFFA4,  # cbnz  w4, -3 instructions - back to the ldaxr
        0xAA0203E0,  # mov   x0, x2  - what was there before
    ], size)


_ARM64_STORES = {
    8: 0xF9000020,  # str  x0, [x1]
    4: 0xB9000020,  # str  w0, [x1]
    2: 0x79000020,  # strh w0, [x1]
    1: 0x39000020,  # strb w0, [x1]
}


def _mov(register: int, value: int) -> list[int]:
    value &= 0xFFFFFFFFFFFFFFFF
    instructions = [0xD2800000 | ((value & 0xFFFF) << 5) | register]
    for halfword in range(1, 4):
        part = (value >> (halfword * 16)) & 0xFFFF
        if part:
            instructions.append(0xF2800000 | (halfword << 21) | (part << 5) | register)
    return instructions


def _adrp_add(register: int, instruction_address: int, target: int) -> tuple[int, int]:
    """``adrp Xd, page(target)`` then ``add Xd, Xd, #offset-in-page``.

    ADR alone carries a signed 21-bit byte displacement, so it reaches about a
    megabyte. A module of any size puts its literals further away than that -
    a 113,000-line translation unit did - and the pair reaches +/-4 GB, which
    is the whole address space these images occupy.
    """

    pages = ((target & ~0xFFF) - (instruction_address & ~0xFFF)) >> 12
    if not -(1 << 20) <= pages < (1 << 20):
        raise ValueError("arm64 literal is outside ADRP range")
    encoded = pages & 0x1FFFFF
    adrp = (
        0x90000000
        | ((encoded & 3) << 29)
        | (((encoded >> 2) & 0x7FFFF) << 5)
        | register
    )
    add = 0x91000000 | ((target & 0xFFF) << 10) | (register << 5) | register
    return adrp, add


def _adr(register: int, distance: int) -> int:
    if not -(1 << 20) <= distance < (1 << 20):
        raise ValueError("arm64 literal is outside ADR range")
    encoded = distance & 0x1FFFFF
    return 0x10000000 | ((encoded & 3) << 29) | (((encoded >> 2) & 0x7FFFF) << 5) | register


def _frame_bytes(stack_slots: int, base: int = 0, owner: str = "this module") -> int:
    check_stack_slots(stack_slots, owner)
    return (base + stack_slots * 8 + 15) & ~15


def _stack_move(words: "list[int]", take: int, put: int) -> None:
    """Carry eight bytes from one place on the stack to another, through x9.

    Eight bytes either way whether the argument is a pointer or a double: the
    cell is the same size and the bits are the same bits. x9 is a scratch
    register the caller does not have to preserve, and by this point every
    argument has been worked out already, so there is nothing of ours in it.
    """

    if take % 8 or put % 8 or take // 8 > 0xFFF or put // 8 > 0xFFF:
        raise ValueError(
            "ARM64 external call arguments do not fit the addressable range "
            "of one frame"
        )
    words.append(0xF94003E9 | ((take // 8) << 10))  # ldr x9, [sp, #take]
    words.append(0xF90003E9 | ((put // 8) << 10))   # str x9, [sp, #put]


def _sub_sp(amount: int) -> int:
    if not 0 <= amount <= 0xFFF:
        raise ValueError("ARM64 native stack frame exceeds immediate range")
    return 0xD10003FF | (amount << 10)


def _frame_sub(amount: int) -> list[int]:
    """Lower ``sub sp, sp, #amount`` for a frame of any supported size.

    SUB (immediate) carries a 12-bit immediate with an optional 12-bit left
    shift, so a frame larger than 4095 bytes needs the shifted form as well.
    C local arrays make that a routine size, not an exotic one.
    """

    if amount == 0:
        return []
    if amount < 0 or amount > 0xFFF + (0xFFF << 12):
        raise ValueError("ARM64 native stack frame exceeds immediate range")
    words: list[int] = []
    high = amount >> 12
    if high:
        words.append(0xD14003FF | (high << 10))  # sub sp, sp, #high, lsl #12
    low = amount & 0xFFF
    if low:
        words.append(_sub_sp(low))
    return words


def _frame_add(amount: int) -> list[int]:
    """Lower ``add sp, sp, #amount``, the mirror image of :func:`_frame_sub`."""

    if amount == 0:
        return []
    if amount < 0 or amount > 0xFFF + (0xFFF << 12):
        raise ValueError("ARM64 native stack frame exceeds immediate range")
    words: list[int] = []
    high = amount >> 12
    if high:
        words.append(0x914003FF | (high << 10))  # add sp, sp, #high, lsl #12
    low = amount & 0xFFF
    if low:
        words.append(0x910003FF | (low << 10))  # add sp, sp, #low
    return words


#: The register that holds the base of the module's static storage block for
#: the whole run. X28 is callee-saved in AAPCS64 and this backend never writes
#: it anywhere else, so a value established once in the entry prologue is still
#: there inside every function body and after every external (libSystem) call.
#: That is what lets a C file-scope variable be one object shared by the entry
#: point and every function, none of which share a stack frame.
#:
#: This holds only while every call goes *outward*. A function this backend
#: compiles can now also be called *inward* - ``PyCFunction_New`` hands one to
#: CPython, which calls it back from inside its own frames. X28 is callee-saved,
#: which means a frame that uses it saves the old value and puts its own there
#: until it returns: while CPython's frame is live, X28 is CPython's. A callback
#: entered from there reads whatever CPython left, and a static read through it
#: is a wild load. So an image whose functions can be called back addresses its
#: statics without a register - see ``image_statics``.
_STATIC_BASE = 28


def _static_address(offset: int) -> list[int]:
    """Place the address of static byte ``offset`` in X0."""

    if offset < 0:
        raise ValueError("a static-storage offset cannot be negative")
    if offset <= 0xFFF:
        # add x0, x28, #offset
        return [0x91000000 | (offset << 10) | (_STATIC_BASE << 5)]
    # mov x0, #offset; add x0, x28, x0
    return [*_mov(0, offset), 0x8B000000 | (_STATIC_BASE << 5)]


#: How far the scaled 12-bit immediate of LDR/STR reaches from the frame
#: pointer. Past this an access needs a base register computed first.
_SLOT_IMMEDIATE_REACH = 0x7FF8

#: The register a far frame reference computes its base in. X17 is IP1, and
#: this backend writes it nowhere else: X0 is the expression result, X1 the
#: temporary, X2-X9 carry call, syscall and shuffle values, X16 is the syscall
#: number and the indirect-call target, X28 is the static base. So nothing can
#: be holding a live value in it when a slot is addressed -- which matters most
#: for ``HeapAlloc``, where X0 and X1 hold the size and the old bump pointer
#: across three slot accesses, and for a prologue that spills X0-X7 one at a
#: time. The two words are always emitted adjacently with no branch between
#: them, so nothing can be scheduled or patched into the middle.
_SLOT_SCRATCH = 17


def _frame_reference(offset: int, encoding: int, rt: int) -> list[int]:
    """Address ``[x29, #offset]`` with ``encoding``, at any reachable offset.

    Inside the immediate's reach this is the single word it has always been.
    Past it the high 12 bits of the offset go into X17 with an ADD (immediate,
    shifted), and the same scaled-immediate form then addresses the remaining
    low 12 bits off X17. Offsets are always 8-aligned, so the low part is too
    and the scaled encoding still applies.
    """

    if offset <= _SLOT_IMMEDIATE_REACH:
        # Rn=x29 (0x1D) is encoded in bits [9:5].
        return [encoding | ((offset // 8) << 10) | (29 << 5) | rt]
    high = offset >> 12
    if high > 0xFFF:
        raise ValueError(
            f"ARM64 frame reference at offset {offset} is beyond the "
            f"{(0xFFF << 12) + 0xFF8}-byte reach of a frame-pointer address"
        )
    return [
        # add x17, x29, #high, lsl #12
        0x91400000 | (high << 10) | (29 << 5) | _SLOT_SCRATCH,
        encoding | (((offset & 0xFFF) // 8) << 10) | (_SLOT_SCRATCH << 5) | rt,
    ]


def _slot_instruction(load: bool, slot: int, slot_base: int, rt: int = 0) -> list[int]:
    offset = slot_base + slot * 8
    if offset < 0 or offset & 7:
        raise ValueError(f"ARM64 stack slot offset {offset} is not a frame cell")
    # ldr/str x<rt>, [x29, #offset]
    return _frame_reference(offset, 0xF9400000 if load else 0xF9000000, rt)


def _slot_address(slot: int, slot_base: int) -> list[int]:
    """Place the address of stack slot ``slot`` in X0."""

    offset = slot_base + slot * 8
    if offset < 0:
        raise ValueError("ARM64 native variable is outside stack-slot range")
    if offset <= 0xFFF:
        return [0x91000000 | (offset << 10) | (29 << 5)]  # add x0, x29, #offset
    return [*_mov(0, offset), 0x8B0003A0]  # mov x0, #offset; add x0, x29, x0


def _float_slot_instruction(load: bool, slot: int, slot_base: int) -> list[int]:
    """Load or store a double between stack slot ``slot`` and D0."""
    offset = slot_base + slot * 8
    if offset < 0 or offset & 7:
        raise ValueError(f"ARM64 stack slot offset {offset} is not a frame cell")
    # ldr/str d0, [x29, #offset]
    return _frame_reference(offset, 0xFD400000 if load else 0xFD000000, 0)


def _condition_code(operator: str) -> int:
    conditions = {
        "eq": 0x0,
        "ne": 0x1,
        "ge": 0xA,
        "lt": 0xB,
        "gt": 0xC,
        "le": 0xD,
        # Unsigned orderings. C compares two unsigned 64-bit values with these,
        # and using the signed forms instead is exactly how 0xFFFFFFFFFFFFFFFF
        # would compare as less than 1.
        "uge": 0x2,  # hs / cs
        "ult": 0x3,  # lo / cc
        "ugt": 0x8,  # hi
        "ule": 0x9,  # ls
    }
    try:
        return conditions[operator]
    except KeyError as error:
        raise ValueError(f"unknown ARM64 comparison {operator!r}") from error


def _float_condition_code(operator: str) -> int:
    """Condition codes for FCMP, where the integer ones are not interchangeable.

    An IEEE comparison has four outcomes, not three: FCMP sets NZCV to 0011
    when either operand is NaN, and C requires every relational operator to be
    false in that case. The signed integer codes LT (N!=V) and LE (Z=1 or
    N!=V) are both TRUE for that flag pattern, so ``x < y`` with a NaN operand
    would answer yes. MI (N=1) and LS (C=0 or Z=1) are the ordered forms and
    answer no, which is what C requires.
    """

    conditions = {
        "eq": 0x0,  # eq  -- Z=1, and unordered clears Z
        "ne": 0x1,  # ne
        "lt": 0x4,  # mi  -- ordered less than
        "le": 0x9,  # ls  -- ordered less than or equal
        "gt": 0xC,  # gt
        "ge": 0xA,  # ge
    }
    try:
        return conditions[operator]
    except KeyError as error:
        raise ValueError(f"unknown ARM64 float comparison {operator!r}") from error


@dataclass
class _Refs:
    """Fixups collected while encoding the darwin dynamic (extern) image.

    ``strings`` records ``(word_index, data, register)`` for ADR loads of
    embedded constant byte blobs; ``externs`` records ``(word_index, symbol)``
    for each ``adrp x16``/``ldr x16``/``blr x16`` GOT call site so the Mach-O
    writer can point it at the bound symbol pointer. ``calls`` records
    ``(word_index, function name)`` for each internal ``bl``, patched with the
    real displacement once every body's offset in ``.text`` is known; and
    ``addresses`` records ``(word_index, function name)`` for each ``adr x0``
    that materializes a function's entry address, patched the same way.
    """

    strings: list[tuple[int, bytes, int]] = field(default_factory=list)
    externs: list[tuple[int, str]] = field(default_factory=list)
    calls: list[tuple[int, str]] = field(default_factory=list)
    addresses: list[tuple[int, str]] = field(default_factory=list)
    #: ``(word_index, byte offset into static storage)`` for each ``adrp``/
    #: ``add`` pair that computes the address of a static object. Filled in
    #: only when ``image_statics`` is set, and patched by the Mach-O writer
    #: once the ``__DATA`` address is known.
    statics: list[tuple[int, int]] = field(default_factory=list)
    #: True when static storage lives in the image's writable ``__DATA``
    #: rather than in a mapping reached through X28. See ``_static_address``.
    image_statics: bool = False


def _external_call(
    words: list[int], expression: "ExternCall", slot_base: int, refs: "_Refs | None"
) -> None:
    """Emit an AAPCS64 call to a dynamically bound external symbol.

    AAPCS64 allocates the general-purpose and the SIMD&FP argument registers
    from two INDEPENDENT counters: the first integer argument goes in x0 no
    matter how many doubles precede it, and the first double goes in d0 no
    matter how many words precede it. ``ldexp(double, int)`` is the smallest
    call that shows it -- the double is in d0 and the exponent in x0, both
    "first". Allocating from one shared counter would put the exponent in x1
    and leave the callee reading whatever the last call left there.
    """

    if refs is None:
        raise TypeError("ARM64 external calls require the darwin dynamic encoder")
    # A per-position (is_float, register) plan, from a forward scan with the two
    # counters AAPCS64 defines. The register is NOT the argument's position once
    # the two kinds are mixed.
    # Each entry is (is_float, register) for one that travels in a register,
    # or (is_float, None) with a place in `on_the_stack` for one that does
    # not. A register class running out does not stop the other: a double
    # after eight words is still d0, which is what the two counters mean.
    plan: "list[tuple[bool, int | None]]" = []
    on_the_stack: "list[int]" = []
    integers = floats = 0
    for position, argument in enumerate(expression.arguments):
        if is_float_expression(argument):
            if floats < 8:
                plan.append((True, floats))
                floats += 1
                continue
        elif integers < 8:
            plan.append((False, integers))
            integers += 1
            continue
        plan.append((is_float_expression(argument), None))
        on_the_stack.append(position)
    # Where the callee looks for the rest: one eight-byte cell each, in the
    # order they were written, starting at the stack pointer as it stands
    # when the call is made. Rounded to 16 because sp has to be.
    outgoing = (len(on_the_stack) * 8 + 15) & ~15

    in_place = not on_the_stack and _arguments_in_registers(
        words, expression.arguments, slot_base, refs
    )
    for argument, (is_float, _register) in zip(
        () if in_place else expression.arguments, plan
    ):
        if is_float:
            _float_expression(words, argument, slot_base, refs)  # arg -> d0
            words.extend((_sub_sp(16), 0xFD0003E0))  # str d0, [sp]
        else:
            _expression(words, argument, slot_base, refs)  # arg -> x0
            words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
    parked = 0 if in_place else 16 * len(expression.arguments)
    words.extend(_frame_sub(outgoing))

    # Argument `position` was parked at [sp + outgoing + (last - position)*16]:
    # they were written in order and the stack grows down.
    last = len(expression.arguments) - 1
    for cell, position in enumerate(on_the_stack):
        _stack_move(
            words, outgoing + (last - position) * 16, cell * 8
        )
    for position, (is_float, register) in enumerate(() if in_place else plan):
        if register is None:
            continue
        where = (outgoing + (last - position) * 16) // 8
        if where > 0xFFF:
            raise ValueError(
                "ARM64 external call arguments do not fit the addressable "
                "range of one frame"
            )
        if is_float:
            words.append(0xFD4003E0 | (where << 10) | register)
        else:
            words.append(0xF94003E0 | (where << 10) | register)
    call_index = len(words)
    # adrp x16, <got page>; ldr x16, [x16, #got_off]; blr x16. The two leading
    # words are placeholders patched by the Mach-O writer once the GOT address
    # is known; the result is returned by the callee in x0.
    words.extend((0x90000010, 0xF9400210, 0xD63F0200))
    refs.externs.append((call_index, expression.symbol))
    words.extend(_frame_add(outgoing + parked))
    # AAPCS64 leaves bits 32-63 of x0 UNSPECIFIED when the callee returns a
    # 32-bit type, so a C ``int`` result must be widened before it is treated
    # as a signed 64-bit value. Skipping this makes CPython's -1 failure return
    # read as 4294967295, so `if (rc < 0)` never fires and a pending exception
    # is silently swallowed.
    if expression.result == "i32":
        words.append(0x93407C00)  # sxtw x0, w0
    elif expression.result == "u32":
        words.append(0x2A0003E0)  # mov w0, w0 (zero-extends into x0)
    elif expression.result == "u8":
        # A C ``_Bool``/``BOOL`` is one byte wide, so the same rule leaves bits
        # 8-63 unspecified: the callee is free to return 0x1 in a register that
        # still holds a stale 0x7FFF00 in the bits above it.
        words.append(0x53001C00)  # uxtb w0, w0
    # An "f64" result is already the double the caller wants, in d0, and x0
    # holds nothing meaningful -- which is why _expression refuses this node.


#: The maximum number of arguments an internal call passes. AAPCS64 gives eight
#: integer parameter registers; anything past that has to be passed on the
#: stack, which this backend does not implement and therefore rejects.
ARM64_ARGUMENT_REGISTERS = 8

#: Label name reserved for a function's epilogue. Every ``Return`` branches
#: here rather than duplicating the teardown. The character is not producible
#: by any frontend label, so it cannot collide with an IR label.
_EPILOGUE = "\0epilogue"


def _arguments_in_registers(
    words: list[int], arguments, slot_base: int, refs
) -> bool:
    """Put up to eight integer arguments in X0-X7; False if that is not it.

    Every argument used to be worked out, pushed, and popped into its
    register once all were done, because working out one can use any
    register. Most arguments are a variable or a constant, though, and
    those can be loaded straight into place after the last one that needs
    working out. The order things are evaluated in does not change: what is
    worked out is still worked out left to right, and what is merely read
    was always read after it.
    """

    count = len(arguments)
    if count > ARM64_ARGUMENT_REGISTERS or any(
        is_float_expression(argument) for argument in arguments
    ):
        return False
    arguments = [_plain(argument) for argument in arguments]
    last = -1
    for index, argument in enumerate(arguments):
        if not _leaf(argument, slot_base):
            last = index
    for index in range(last):
        _expression(words, arguments[index], slot_base, refs)
        words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
    if last >= 0:
        _expression(words, arguments[last], slot_base, refs)
        if last:
            words.append(0xAA0003E0 | last)  # mov x<last>, x0
    for index in reversed(range(max(last, 0))):
        words.append(0xF84107E0 | index)  # ldr x<index>, [sp], #16
    for index in range(last + 1, count):
        _leaf_into(words, arguments[index], slot_base, index)
    return True


def _internal_call(
    words: list[int], expression: "Call", slot_base: int, refs: "_Refs | None"
) -> None:
    """Emit an AAPCS64 call to another function in this image.

    Each argument is evaluated into X0 and immediately spilled to a 16-byte
    stack cell, because evaluating the next one would otherwise clobber it (the
    expression encoder owns X0-X2 outright). The cells are then popped into
    X0-X7 in reverse, which both keeps SP 16-byte aligned throughout and leaves
    SP exactly where it started before the ``bl``.
    """

    if refs is None:
        raise ValueError(
            "ARM64 internal calls are not supported by this encoder; the "
            "call-capable encoders are encode_darwin/encode_darwin_extern and "
            "encode_linux"
        )
    count = len(expression.arguments)
    if _arguments_in_registers(words, expression.arguments, slot_base, refs):
        refs.calls.append((len(words), expression.name))
        words.append(0)  # bl <function> (patched once every body is placed)
        return
    # Every argument is evaluated left to right into its own 16-byte cell
    # first, so a later argument (which may itself contain a call) cannot
    # clobber an earlier result.
    for argument in expression.arguments:
        _expression(words, argument, slot_base, refs)  # arg -> x0
        words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
    # Cell for argument i sits at [sp + (count - 1 - i) * 16].
    spilled = count * 16
    overflow = max(0, count - ARM64_ARGUMENT_REGISTERS)
    area = (overflow * 8 + 15) & ~15  # AAPCS64 keeps sp 16-byte aligned
    if area:
        words.extend(_frame_sub(area))
        # Arguments past the eighth are passed in memory at [sp], [sp+8], ...
        for index in range(ARM64_ARGUMENT_REGISTERS, count):
            source = area + (count - 1 - index) * 16
            destination = (index - ARM64_ARGUMENT_REGISTERS) * 8
            words.append(0xF94003E9 | ((source // 8) << 10))  # ldr x9, [sp, #src]
            words.append(0xF90003E9 | ((destination // 8) << 10))  # str x9, [sp, #dst]
    for index in range(min(count, ARM64_ARGUMENT_REGISTERS)):
        offset = area + (count - 1 - index) * 16
        words.append(0xF94003E0 | index | ((offset // 8) << 10))  # ldr xN, [sp, #off]
    refs.calls.append((len(words), expression.name))
    words.append(0)  # bl <function> (patched once every body offset is known)
    if area + spilled:
        words.extend(_frame_add(area + spilled))


def _indirect_call(
    words: list[int], expression: "IndirectCall", slot_base: int, refs: "_Refs | None"
) -> None:
    """Emit an AAPCS64 call through a computed address.

    The only difference from :func:`_internal_call` is where the target comes
    from. It is evaluated FIRST and spilled below the arguments, so a target
    expression is evaluated exactly once and before them, and so nothing an
    argument computes can clobber it. It is then popped into X16 (the
    intra-procedure scratch register, which no argument occupies) immediately
    before the ``blr``.
    """

    if refs is None:
        raise ValueError(
            "ARM64 indirect calls are not supported by this encoder; the "
            "call-capable encoders are encode_darwin/encode_darwin_extern and "
            "encode_linux"
        )
    count = len(expression.arguments)
    _expression(words, expression.target, slot_base, refs)  # target -> x0
    words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
    if _arguments_in_registers(words, expression.arguments, slot_base, refs):
        words.append(0xF84107F0)  # ldr x16, [sp], #16
        words.append(0xD63F0200)  # blr x16
        return
    for argument in expression.arguments:
        _expression(words, argument, slot_base, refs)  # arg -> x0
        words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
    # Cell for argument i sits at [sp + (count - 1 - i) * 16], and the
    # target's - pushed first, so deepest - at [sp + count * 16].
    spilled = (count + 1) * 16
    # Past the eighth the arguments are passed in memory, exactly as a direct
    # call passes them. Without this a call through a table was refused at
    # nine, and `IDispatch::Invoke` takes eight and an object.
    overflow = max(0, count - ARM64_ARGUMENT_REGISTERS)
    area = (overflow * 8 + 15) & ~15  # AAPCS64 keeps sp 16-byte aligned
    if area:
        words.extend(_frame_sub(area))
        for index in range(ARM64_ARGUMENT_REGISTERS, count):
            source = area + (count - 1 - index) * 16
            destination = (index - ARM64_ARGUMENT_REGISTERS) * 8
            words.append(0xF94003E9 | ((source // 8) << 10))  # ldr x9, [sp, #src]
            words.append(0xF90003E9 | ((destination // 8) << 10))  # str x9, [sp, #dst]
    for index in range(min(count, ARM64_ARGUMENT_REGISTERS)):
        offset = area + (count - 1 - index) * 16
        words.append(0xF94003E0 | index | ((offset // 8) << 10))  # ldr xN, [sp, #off]
    # Last, so that loading it cannot disturb an argument register: X16 is
    # the intra-procedure scratch, which no argument occupies.
    words.append(0xF94003F0 | (((area + count * 16) // 8) << 10))  # ldr x16
    words.append(0xD63F0200)  # blr x16
    if area + spilled:
        words.extend(_frame_add(area + spilled))


#: Where one operand waits while the other is worked out, when working the
#: other out calls nothing. X10-X15 are scratch in every ABI this backend
#: writes for, and nothing else here touches them: X0 is the result, X1 the
#: second operand, X2-X9 carry call and syscall values, X16 and X17 are the
#: linker's and the far-frame base. One register for each level of nesting;
#: an expression nested deeper than this goes to the stack as it always did.
_HELD = (10, 11, 12, 13, 14, 15)

def _plain(expression):
    """`expression` without a narrowing that leaves it as it was.

    `(int)x` where `x` is an `int` variable is written as a load inside a
    pair of shifts. The shifts change nothing, and with them gone what is
    left is a plain load, which can go straight into any register.
    """

    while (
        isinstance(expression, IntBinary)
        and isinstance(expression.right, IntConstant)
        and (expression.operator, expression.right.value) in _NARROWED
        and isinstance(expression.left, IntBinary)
        and expression.left.operator == "lshift"
        and expression.left.right == expression.right
        and _already_narrow(
            expression.left.left, expression.operator, expression.right.value
        )
    ):
        expression = expression.left.left
    return expression


def _leaf(expression, slot_base: int) -> bool:
    """Whether this can be put straight into any register, in one step.

    A constant, a slot, a slot's address - and a variable of this frame,
    which the C front end reads through its address but which is one load
    off X29 all the same.
    """

    if isinstance(expression, (IntConstant, IntLoad, SlotAddress)):
        return True
    return (
        isinstance(expression, HeapLoad)
        and (expression.size, bool(expression.signed)) in _ARM64_LOADS
        and (
            _home(expression.address) is not None
            or _in_this_frame(expression.address, expression.size, slot_base)
            is not None
        )
    )

#: id(expression) -> (expression, whether it is simple). The expression is
#: kept so that its id cannot be handed to another object while the answer
#: is remembered.
_SIMPLE: dict = {}


def _simple(expression) -> bool:
    """Whether working this out calls nothing.

    That is what lets another value wait in a register across it: what is
    simple uses X0-X2 and D0-D1, and the waiting registers of the levels
    below its own. A call may use every scratch register.
    """

    known = _SIMPLE.get(id(expression))
    if known is not None and known[0] is expression:
        return known[1]
    if isinstance(
        expression,
        (IntConstant, IntLoad, SlotAddress, GlobalAddress, FunctionAddress,
         CStringConstant, StackPointer),
    ):
        answer = True
    elif isinstance(expression, IntUnary):
        answer = _simple(expression.operand)
    elif isinstance(expression, (IntBinary, IntCompare)):
        answer = _simple(expression.left) and _simple(expression.right)
    elif isinstance(expression, HeapLoad):
        answer = _simple(expression.address)
    elif isinstance(expression, (FloatConstant, FloatLoad)):
        answer = True
    elif isinstance(expression, FloatUnary):
        answer = _simple(expression.operand)
    elif isinstance(expression, (FloatBinary, FloatCompare)):
        answer = _simple(expression.left) and _simple(expression.right)
    elif isinstance(expression, (IntToFloat, BitsFloat, FloatToInt, FloatBits)):
        answer = _simple(expression.value)
    else:
        answer = False
    if len(_SIMPLE) > 200_000:
        _SIMPLE.clear()
    _SIMPLE[id(expression)] = (expression, answer)
    return answer




class _Written(threading.local):
    """What is true of the body one thread is writing.

    Two programs can be compiled at once, a thread each, and what is known
    of one body - where its last label fell, which slots live in registers -
    is not true of the other's. Kept in the module, one thread's label was
    forgotten when another's was noted, and a load was taken from a store
    that a jump could arrive after.
    """

    def __init__(self) -> None:
        # The list of words a label was last put in, and how long it was
        # then. A label is somewhere control arrives from elsewhere, so what
        # the word before it left in a register is not known after it.
        self.labelled: list = [None, -1]
        self.homes: "dict[int, int]" = {}
        # slot -> D register, for a slot that only ever holds a double.
        self.float_homes: "dict[int, int]" = {}


_WRITING = _Written()


def _label_here(words: list[int]) -> None:
    _WRITING.labelled[0] = words
    _WRITING.labelled[1] = len(words)


def _follows(words: list[int], instruction: "list[int]") -> bool:
    """Whether the word just written is this one, with no label between."""

    return (
        len(instruction) == 1
        and bool(words)
        and words[-1] == instruction[0]
        and not (_WRITING.labelled[0] is words and _WRITING.labelled[1] == len(words))
    )


def _load_slot(words: list[int], slot: int, slot_base: int, rt: int) -> None:
    """ldr x<rt>, [slot] - unless X0 was stored there the word before.

    A statement's value is put in a slot of its own and read back by the
    next thing that uses it, usually at once: `str x0, [slot]` then
    `ldr x0, [slot]`. The value is still in X0.
    """

    home = _WRITING.homes.get(slot) if _WRITING.homes else None
    if home is not None:
        store = 0xAA0003E0 | home  # mov x<home>, x0
        if words and words[-1] == store and not (
            _WRITING.labelled[0] is words and _WRITING.labelled[1] == len(words)
        ):
            # Just put there from X0, which still holds it.
            if rt:
                words.append(0xAA0003E0 | rt)  # mov x<rt>, x0
            return
        words.append(0xAA0003E0 | (home << 16) | rt)  # mov x<rt>, x<home>
        return
    if _follows(words, _slot_instruction(False, slot, slot_base, 0)):
        if rt:
            words.append(0xAA0003E0 | rt)  # mov x<rt>, x0
        return
    words.extend(_slot_instruction(True, slot, slot_base, rt))


def _store_slot(words: list[int], slot: int, slot_base: int, rt: int = 0) -> None:
    """str x<rt>, [slot] - or into the register the slot lives in."""

    home = _WRITING.homes.get(slot) if _WRITING.homes else None
    if home is not None:
        words.append(0xAA0003E0 | (rt << 16) | home)  # mov x<home>, x<rt>
        return
    words.extend(_slot_instruction(False, slot, slot_base, rt))


def _leaf_into(words: list[int], expression, slot_base: int, rt: int) -> None:
    """Place what `_leaf` said yes to in X<rt>."""

    if isinstance(expression, IntConstant):
        words.extend(_mov(rt, expression.value))
    elif isinstance(expression, IntLoad):
        _load_slot(words, expression.slot, slot_base, rt)
    elif isinstance(expression, HeapLoad) and _home(expression.address) is not None:
        words.append(
            _from_home(
                _home(expression.address),
                expression.size,
                bool(expression.signed),
                rt,
            )
        )
    elif isinstance(expression, HeapLoad):
        scaled = _in_this_frame(expression.address, expression.size, slot_base)
        words.append(
            _ARM64_LOADS[expression.size, bool(expression.signed)]
            | (scaled << 10)
            | (29 << 5)
            | rt
        )
    elif rt == 0:
        words.extend(_slot_address(expression.slot, slot_base))
    else:
        offset = slot_base + expression.slot * 8
        if offset < 0:
            raise ValueError("ARM64 native variable is outside stack-slot range")
        if offset <= 0xFFF:
            # add x<rt>, x29, #offset
            words.append(0x91000000 | (offset << 10) | (29 << 5) | rt)
        else:
            # mov x<rt>, #offset; add x<rt>, x29, x<rt>
            words.extend(_mov(rt, offset))
            words.append(0x8B000000 | (rt << 16) | (29 << 5) | rt)


def _two_operands(
    words: list[int], expression, slot_base: int, refs, depth: int,
    immediate=None,
) -> "int | None":
    """Left operand in X0 and right in X1 - or right as an immediate.

    `immediate` is asked whether the right operand, when it is a constant,
    can be written into the instruction itself; if it says yes, only X0 is
    loaded and the constant is returned.

    Operands went through the stack: push the left, work out the right, pop.
    That is five instructions and two memory accesses around every operator,
    and most right operands are a constant or a variable, which can simply
    be loaded into X1 after the left is in X0.
    """

    left, right = _plain(expression.left), _plain(expression.right)
    if _leaf(right, slot_base):
        _expression(words, left, slot_base, refs, depth)
        if (
            immediate is not None
            and isinstance(right, IntConstant)
            and immediate(right.value)
        ):
            return right.value
        _leaf_into(words, right, slot_base, 1)
        return None
    if _leaf(left, slot_base) and _simple(right):
        # Nothing the right does can change what the left reads, so it does
        # not matter that the left is read second.
        _expression(words, right, slot_base, refs, depth)
        words.append(0xAA0003E1)  # mov x1, x0
        _leaf_into(words, left, slot_base, 0)
        return None
    if depth < len(_HELD) and _simple(right):
        held = _HELD[depth]
        _expression(words, left, slot_base, refs, depth)
        words.append(0xAA0003E0 | held)  # mov x<held>, x0
        _expression(words, right, slot_base, refs, depth + 1)
        words.append(0xAA0003E1)  # mov x1, x0
        words.append(0xAA0003E0 | (held << 16))  # mov x0, x<held>
        return None
    _expression(words, left, slot_base, refs, depth)
    words.extend((_sub_sp(16), 0xF90003E0))  # push x0 in a 16-byte slot
    _expression(words, right, slot_base, refs, depth)
    words.extend((0xAA0003E1, 0xF94003E0, 0x910043FF))  # x1=x0; pop x0
    return None


def _fits_twelve_bits(value: int) -> bool:
    return 0 <= value <= 0xFFF


def _compare(
    words: list[int], expression, slot_base: int, refs, depth: int
) -> None:
    """Set the flags for an IntCompare's two operands."""

    constant = _two_operands(
        words, expression, slot_base, refs, depth, _fits_twelve_bits
    )
    if constant is None:
        words.append(0xEB01001F)  # cmp x0, x1
    else:
        words.append(0xF100001F | (constant << 10))  # cmp x0, #constant


#: `(x << n) >> n` is how a value is cut to a narrower width, and it is
#: written around nearly every `int` operation. Each is one instruction.
_NARROWED = {
    ("rshift", 32): 0x93407C00,  # sxtw x0, w0
    ("rshift", 48): 0x93403C00,  # sxth x0, w0
    ("rshift", 56): 0x93401C00,  # sxtb x0, w0
    ("urshift", 32): 0x2A0003E0,  # mov w0, w0  (clears the upper half)
    ("urshift", 48): 0x92403C00,  # and x0, x0, #0xffff
    ("urshift", 56): 0x92401C00,  # and x0, x0, #0xff
}


#: The registers a variable can live in for the length of a function. They
#: are callee-saved in every ABI this backend writes for, so a call leaves
#: them alone - and a function that uses one saves and restores it. X28 is
#: not among them: it may hold the static base.
_HOME_REGISTERS = (19, 20, 21, 22, 23, 24, 25, 26, 27)

#: `_WRITING.homes` is slot -> register for the body being written: empty
#: for a body whose front end did not say its slots may be kept in registers.


def _walk(node, parent, found) -> None:
    """Call `found(node, parent)` on every IR node under `node`."""

    found(node, parent)
    for name in getattr(type(node), "__slots__", ()):
        value = getattr(node, name)
        if isinstance(value, tuple):
            for item in value:
                if hasattr(type(item), "__slots__"):
                    _walk(item, node, found)
        elif hasattr(type(value), "__slots__"):
            _walk(value, node, found)


#: Where a double lives for the length of a function. The low half of
#: D8-D15 is callee-saved, as X19-X27 are.
_FLOAT_HOME_REGISTERS = (8, 9, 10, 11, 12, 13, 14, 15)


def _reads_a_double(node, parent, grand) -> bool:
    """Whether this use of a slot's address reads or writes a whole double."""

    if isinstance(parent, HeapLoad):
        return (
            parent.size == 8
            and isinstance(grand, BitsFloat)
            and grand.size == 8
            and grand.value is parent
        )
    if isinstance(parent, HeapStore) and parent.size == 8:
        value = _plain(parent.value)
        return isinstance(value, FloatBits) and value.size == 8
    return False


def _walk_with_grandparent(node, parent, grand, found) -> None:
    found(node, parent, grand)
    for name in getattr(type(node), "__slots__", ()):
        value = getattr(node, name)
        if isinstance(value, tuple):
            for item in value:
                if hasattr(type(item), "__slots__"):
                    _walk_with_grandparent(item, node, parent, found)
        elif hasattr(type(value), "__slots__"):
            _walk_with_grandparent(value, node, parent, found)


def _homes_for(
    operations, parameters: int
) -> "tuple[dict[int, int], dict[int, int]]":
    """Which slots of this body can live in a register, and which register.

    A slot can when its address is used for nothing but loads and stores of
    one width, written right there: then no pointer to it exists and nothing
    reads it at another width. A slot named by number is the same thing at
    the full width. That is what an ordinary local variable, a parameter or
    a statement's own temporary looks like once the C front end has lowered
    it, and keeping one in memory makes every use of it a load and every
    change a store - a loop counter goes through memory twice a turn, and
    the processor has to wait for it each time.

    There are nine registers, and two slots share one when they are never
    alive together. A slot is alive from the first operation that names it
    to the last, and through the whole of any loop that span touches: a
    jump back is the only way to reach an earlier operation, so nothing can
    get from one use to another by a path that leaves the span. When more
    are alive at once than there are registers, the ones used least stay in
    the frame - counting a use inside a loop as eight outside it, and a
    variable above a temporary, since a variable is what carries a value
    round a loop.

    A slot that is only ever read and written as a double goes in a D
    register instead - the second dictionary answered. In an X register it
    was the right bits in the wrong place: every use moved it across to the
    floating-point side and every change moved it back, and that crossing
    is slower than the arithmetic it was for.
    """

    at = {
        operation.name: index
        for index, operation in enumerate(operations)
        if isinstance(operation, Label)
    }
    loops: "list[tuple[int, int]]" = []
    depth = [0] * (len(operations) + 1)
    for index, operation in enumerate(operations):
        if isinstance(operation, (Jump, JumpIfFalse)):
            start = at.get(operation.target)
            if start is not None and start <= index:
                loops.append((start, index))
                depth[start] += 1
                depth[index + 1] -= 1
    weight: "dict[int, int]" = {}
    widths: "dict[int, set[int]]" = {}
    first: "dict[int, int]" = {}
    last: "dict[int, int]" = {}
    refused: "set[int]" = set()
    kinds: "dict[int, set[str]]" = {}
    nesting = 0
    for index, operation in enumerate(operations):
        nesting += depth[index]
        worth = 8 ** min(nesting, 4)

        def used(slot: int, width: int, value: int) -> None:
            weight[slot] = weight.get(slot, 0) + value
            widths.setdefault(slot, set()).add(width)
            first.setdefault(slot, index)
            last[slot] = index

        def found(node, parent, grand) -> None:
            if isinstance(node, SlotAddress):
                if isinstance(parent, (HeapLoad, HeapStore)) and (
                    parent.address is node
                    and parent.size in (1, 2, 4, 8)
                ):
                    used(node.slot, parent.size, worth * 4)
                    kinds.setdefault(node.slot, set()).add(
                        "double" if _reads_a_double(node, parent, grand) else "word"
                    )
                else:
                    # Its address goes somewhere: it has to have one.
                    refused.add(node.slot)
                return
            for name in getattr(type(node), "__slots__", ()):
                if not name.endswith("slot"):
                    continue
                slot = getattr(node, name)
                if name == "dest_slot" or isinstance(
                    node, (IntLoad, Store, FloatLoad, FloatStore)
                ):
                    # Named by number: the whole cell, read or written
                    # through `_load_slot` and `_store_slot`.
                    used(slot, 8, worth)
                    kinds.setdefault(slot, set()).add(
                        "double"
                        if isinstance(node, (FloatLoad, FloatStore))
                        else "word"
                    )
                else:
                    # Something that works on the frame itself - the
                    # program's arguments, the heap's own bookkeeping.
                    refused.add(slot)

        _walk_with_grandparent(operation, None, None, found)

    spans: "list[tuple[int, int, int]]" = []
    float_spans: "list[tuple[int, int, int]]" = []
    for slot, count in weight.items():
        if slot in refused or len(widths[slot]) != 1:
            continue
        # A parameter arrives in a register and would be stored once;
        # anything else has to be used enough to pay for the save.
        if count < 3 and slot >= parameters:
            continue
        low = -1 if slot < parameters else first[slot]
        high = last[slot]
        grown = True
        while grown:
            grown = False
            for start, end in loops:
                if start <= high and end >= low and (start < low or end > high):
                    low, high = min(low, start), max(high, end)
                    grown = True
        if kinds.get(slot) == {"double"}:
            float_spans.append((low, high, slot))
        else:
            spans.append((low, high, slot))

    def placed(spans, registers) -> "dict[int, int]":
        spans.sort()
        homes: "dict[int, int]" = {}
        free = list(reversed(registers))
        alive: "list[tuple[int, int]]" = []  # (where it ends, slot)
        for low, high, slot in spans:
            for ended in [entry for entry in alive if entry[0] < low]:
                alive.remove(ended)
                free.append(homes[ended[1]])
            if free:
                homes[slot] = free.pop()
                alive.append((high, slot))
                continue
            # None left: the least used of those alive, this one included,
            # stays in the frame.
            least = min(alive, key=lambda entry: weight[entry[1]])
            if weight[least[1]] < weight[slot]:
                alive.remove(least)
                homes[slot] = homes.pop(least[1])
                alive.append((high, slot))
        return homes

    return placed(spans, _HOME_REGISTERS), placed(float_spans, _FLOAT_HOME_REGISTERS)


def _home(address) -> "int | None":
    """The register this address's variable lives in, if it lives in one."""

    if _WRITING.homes and isinstance(address, SlotAddress):
        return _WRITING.homes.get(address.slot)
    return None


def _from_home(home: int, size: int, signed: bool, rt: int) -> int:
    """The instruction that reads a `size`-byte variable out of its register.

    The register holds what was last stored, whole; a narrower variable is
    cut to its width as it is read, the way a load from memory would.
    """

    if size == 8:
        return 0xAA0003E0 | (home << 16) | rt  # mov x<rt>, x<home>
    if size == 4 and not signed:
        return 0x2A0003E0 | (home << 16) | rt  # mov w<rt>, w<home>
    return {
        (4, True): 0x93407C00,  # sxtw
        (2, True): 0x93403C00,  # sxth
        (1, True): 0x93401C00,  # sxtb
        (2, False): 0x92403C00,  # and x<rt>, x<home>, #0xffff
        (1, False): 0x92401C00,  # and x<rt>, x<home>, #0xff
    }[size, bool(signed)] | (home << 5) | rt


def _already_narrow(expression, operator: str, shift: int) -> bool:
    """Whether `expression` is already what `(x << shift) >> shift` makes it.

    A load of that width, extended the same way, is; so is the same
    narrowing written twice, which is what `(int)(a + b)` comes to when the
    sum was an `int` already.
    """

    if isinstance(expression, HeapLoad):
        return (
            expression.size * 8 <= 64 - shift
            and bool(expression.signed) == (operator == "rshift")
        )
    return (
        isinstance(expression, IntBinary)
        and expression.operator == operator
        and expression.right == IntConstant(shift)
        and isinstance(expression.left, IntBinary)
        and expression.left.operator == "lshift"
        and expression.left.right == expression.right
    )


def _float_home(expression) -> "int | None":
    """The D register `expression` is, when it is a double living in one."""

    homes = _WRITING.float_homes
    if not homes:
        return None
    if isinstance(expression, FloatLoad):
        return homes.get(expression.slot)
    if (
        isinstance(expression, BitsFloat)
        and expression.size == 8
        and isinstance(expression.value, HeapLoad)
        and expression.value.size == 8
        and isinstance(expression.value.address, SlotAddress)
    ):
        return homes.get(expression.value.address.slot)
    return None


def _immediate_doubles() -> "dict[int, int]":
    """bits of a double -> the eight bits `fmov d, #imm` spells it with."""

    table = {}
    for imm8 in range(256):
        sign, b6, low = imm8 >> 7, (imm8 >> 6) & 1, imm8 & 0x3F
        exponent = ((b6 ^ 1) << 10) | ((0xFF if b6 else 0) << 2) | (low >> 4)
        table[(sign << 63) | (exponent << 52) | ((low & 0xF) << 48)] = imm8
    return table


_IMMEDIATE_DOUBLES = _immediate_doubles()


def _float_constant(words: list[int], value: float, rd: int) -> None:
    """Put a constant double in D<rd>. X0 is used when it has to be."""

    bits = _float_bits(value)
    if bits == 0:
        words.append(0x6F00E400 | rd)  # movi d<rd>, #0
    elif bits in _IMMEDIATE_DOUBLES:
        # fmov d<rd>, #imm
        words.append(0x1E601000 | (_IMMEDIATE_DOUBLES[bits] << 13) | rd)
    else:
        words.extend(_mov(0, bits))
        words.append(0x9E670000 | rd)  # fmov d<rd>, x0


def _two_floats(
    words: list[int], expression, slot_base: int, refs, depth: int
) -> "tuple[int, int]":
    """The D registers the left and right operands are in.

    Usually D0 and D1, as `_two_operands` does for X. An operand that is a
    double living in a register is used from there and not copied: nothing
    working out the other operand can change it, since a variable changes
    only between statements.
    """

    left, right = expression.left, expression.right
    left_home, right_home = _float_home(left), _float_home(right)
    if right_home is not None:
        if left_home is not None:
            return left_home, right_home
        _float_expression(words, left, slot_base, refs, depth)
        return 0, right_home
    if left_home is not None:
        if isinstance(right, FloatConstant):
            _float_constant(words, right.value, 1)
            return left_home, 1
        _float_expression(words, right, slot_base, refs, depth)
        return left_home, 0
    if isinstance(left, FloatConstant) and not isinstance(right, FloatConstant):
        # A constant is the same whenever it is written down, so the other
        # operand is worked out first and nothing has to wait for it.
        _float_expression(words, right, slot_base, refs, depth)
        _float_constant(words, left.value, 1)
        return 1, 0
    _two_floats_in_d0_d1(words, expression, slot_base, refs, depth)
    return 0, 1


def _two_floats_in_d0_d1(
    words: list[int], expression, slot_base: int, refs, depth: int
) -> None:
    """Left operand in D0 and right in D1."""

    left, right = expression.left, expression.right
    if isinstance(right, FloatLoad) and _WRITING.homes.get(right.slot) is not None:
        _float_expression(words, left, slot_base, refs, depth)
        words.append(0x9E670001 | (_WRITING.homes[right.slot] << 5))  # fmov d1, x<home>
        return
    if isinstance(right, FloatLoad):
        _float_expression(words, left, slot_base, refs, depth)
        offset = slot_base + right.slot * 8
        words.extend(_frame_reference(offset, 0xFD400000, 1))  # ldr d1, [slot]
        return
    if (
        isinstance(right, BitsFloat)
        and right.size == 8
        and isinstance(right.value, HeapLoad)
        and right.value.size == 8
        and _home(right.value.address) is None
        and _in_this_frame(right.value.address, 8, slot_base) is not None
    ):
        # A double that is a variable of this frame.
        _float_expression(words, left, slot_base, refs, depth)
        scaled = _in_this_frame(right.value.address, 8, slot_base)
        words.append(0xFD400001 | (scaled << 10) | (29 << 5))  # ldr d1, [x29, #]
        return
    if isinstance(right, FloatConstant):
        _float_expression(words, left, slot_base, refs, depth)
        _float_constant(words, right.value, 1)
        return
    if depth < len(_HELD) and _simple(right):
        held = 16 + depth  # d16-d31 are scratch
        _float_expression(words, left, slot_base, refs, depth)
        words.append(0x1E604000 | held)  # fmov d<held>, d0
        _float_expression(words, right, slot_base, refs, depth + 1)
        words.append(0x1E604001)  # fmov d1, d0
        words.append(0x1E604000 | (held << 5))  # fmov d0, d<held>
        return
    _float_expression(words, left, slot_base, refs, depth)
    words.extend((_sub_sp(16), 0xFD0003E0))  # str d0, [sp]
    _float_expression(words, right, slot_base, refs, depth)
    # fmov d1,d0; ldr d0,[sp]; add sp,#16
    words.extend((0x1E604001, 0xFD4003E0, 0x910043FF))


def _in_this_frame(address, size: int, slot_base: int) -> "int | None":
    """The scaled offset from X29 of a variable of this frame, or None.

    Asked apart from `_address` because it writes nothing: a store wants to
    know before it has decided the order of its two halves.
    """

    offset = 0
    if (
        isinstance(address, IntBinary)
        and address.operator == "add"
        and isinstance(address.right, IntConstant)
    ):
        offset = address.right.value
        address = address.left
    if isinstance(address, SlotAddress):
        whole = slot_base + address.slot * 8 + offset
        if whole >= 0 and whole % size == 0 and whole // size <= 0xFFF:
            return whole // size
    return None


def _address(
    words: list[int], address, size: int, slot_base: int, refs, depth: int
) -> "tuple[int, int]":
    """Where a load or a store of `size` bytes goes: (base register, imm12).

    A variable of this frame is addressed off X29 with nothing worked out,
    and a constant added to a pointer - a member, an element at a known
    index - goes into the instruction. Otherwise the address is put in X0.
    """

    scaled = _in_this_frame(address, size, slot_base)
    if scaled is not None:
        return 29, scaled
    if (
        isinstance(address, IntBinary)
        and address.operator == "add"
        and isinstance(address.right, IntConstant)
    ):
        offset = address.right.value
        if 0 <= offset and offset % size == 0 and offset // size <= 0xFFF:
            _expression(words, address.left, slot_base, refs, depth)
            return 0, offset // size
    _expression(words, address, slot_base, refs, depth)
    return 0, 0


def _expression(
    words: list[int],
    expression: IntExpression,
    slot_base: int,
    refs: "_Refs | None" = None,
    depth: int = 0,
) -> None:
    """Place one signed 64-bit native integer expression in X0.

    `depth` is how many of the `_HELD` registers hold a waiting operand.
    """

    if isinstance(expression, IntConstant):
        words.extend(_mov(0, expression.value))
        return
    if isinstance(expression, IntLoad):
        _load_slot(words, expression.slot, slot_base, 0)
        return
    if isinstance(expression, SlotAddress):
        words.extend(_slot_address(expression.slot, slot_base))
        return
    if isinstance(expression, StackPointer):
        words.append(0x910003E0)  # mov x0, sp
        return
    if isinstance(expression, GlobalAddress):
        if refs is None:
            # Only the encoders that run _emit_static_block establish X28, and
            # addressing static storage through a register nothing set would
            # store through whatever the loader happened to leave there.
            raise ValueError(
                "ARM64 static storage is not supported by this encoder; the "
                "encoders that establish the static base are encode_darwin/"
                "encode_darwin_extern and encode_linux"
            )
        if refs.image_statics:
            # adrp x0, <page of the static>; add x0, x0, #<offset in page>.
            # PC-relative and register-free, so it reads the same object no
            # matter whose frame called this function. Patched by the writer.
            refs.statics.append((len(words), expression.offset))
            words.extend((0, 0))
        else:
            words.extend(_static_address(expression.offset))
        return
    if isinstance(expression, FunctionAddress):
        if refs is None:
            raise ValueError(
                "ARM64 function addresses are not supported by this encoder; the "
                "call-capable encoders are encode_darwin/encode_darwin_extern "
                "and encode_linux"
            )
        refs.addresses.append((len(words), expression.name))
        # Two words: adrp then add. A single ADR reaches about a megabyte,
        # which a module with a few hundred functions in it outgrows.
        words.extend((0, 0))
        return
    if isinstance(expression, CStringConstant):
        if refs is None:
            raise TypeError(
                "ARM64 C-string constants require the darwin dynamic encoder"
            )
        index = len(words)
        # Two words: adrp then add, patched once the data address is known.
        words.extend((0, 0))
        refs.strings.append((index, expression.data, 0))
        return
    if isinstance(expression, ExternCall):
        if expression.result == "f64":
            raise ValueError(
                f"external call {expression.symbol} returns a double in D0, so "
                "its result is not an integer expression"
            )
        _external_call(words, expression, slot_base, refs)
        return
    if isinstance(expression, Call):
        _internal_call(words, expression, slot_base, refs)
        return
    if isinstance(expression, IndirectCall):
        _indirect_call(words, expression, slot_base, refs)
        return
    if isinstance(expression, IntUnary):
        _expression(words, expression.operand, slot_base, refs, depth)
        if expression.operator == "pos":
            return
        if expression.operator == "neg":
            words.append(0xCB0003E0)  # neg x0, x0
            return
        if expression.operator == "invert":
            words.append(0xAA2003E0)  # mvn x0, x0
            return
        if expression.operator == "not":
            words.extend((0xF100001F, 0x9A9F17E0))  # cmp x0,#0; cset x0,eq
            return
        raise ValueError(f"unknown ARM64 unary operation {expression.operator!r}")
    if isinstance(expression, IntCompare):
        _compare(words, expression, slot_base, refs, depth)
        condition = _condition_code(expression.operator)
        # CSET is CSINC with both inputs XZR and the inverted condition.
        words.append(0x9A9F07E0 | ((condition ^ 1) << 12))
        return
    if isinstance(expression, IntBinary):
        operator = expression.operator
        inner = expression.left
        if (
            isinstance(expression.right, IntConstant)
            and (operator, expression.right.value) in _NARROWED
            and isinstance(inner, IntBinary)
            and inner.operator == "lshift"
            and inner.right == expression.right
        ):
            _expression(words, inner.left, slot_base, refs, depth)
            if not _already_narrow(inner.left, operator, expression.right.value):
                words.append(_NARROWED[operator, expression.right.value])
            return

        def immediate(value: int) -> bool:
            if operator in ("add", "sub"):
                return -0xFFF <= value <= 0xFFF
            if operator == "mul":
                # A power of two: an index scaled to the size of an element.
                return 0 < value < (1 << 63) and value & (value - 1) == 0
            if operator in ("lshift", "rshift", "urshift"):
                return 0 <= value <= 63
            return False

        constant = _two_operands(
            words, expression, slot_base, refs, depth, immediate
        )
        if constant is not None:
            if operator in ("add", "sub"):
                adds = (operator == "add") == (constant >= 0)
                # add/sub x0, x0, #|constant|
                words.append(
                    (0x91000000 if adds else 0xD1000000) | (abs(constant) << 10)
                )
            elif operator in ("lshift", "mul"):
                if operator == "mul":
                    constant = constant.bit_length() - 1
                # lsl x0, x0, #constant  (UBFM)
                words.append(
                    0xD3400000
                    | (((64 - constant) % 64) << 16)
                    | ((63 - constant) << 10)
                )
            elif operator == "rshift":
                words.append(0x9340FC00 | (constant << 16))  # asr x0, x0, #n
            else:
                words.append(0xD340FC00 | (constant << 16))  # lsr x0, x0, #n
            return
        instructions = {
            "add": 0x8B010000,
            "sub": 0xCB010000,
            "mul": 0x9B017C00,
            "and": 0x8A010000,
            "or": 0xAA010000,
            "xor": 0xCA010000,
            "lshift": 0x9AC12000,  # lslv x0, x0, x1
            "rshift": 0x9AC12800,  # asrv x0, x0, x1 (arithmetic)
            "urshift": 0x9AC12400,  # lsrv x0, x0, x1 (logical)
            "sdiv": 0x9AC10C00,  # sdiv x0, x0, x1
            "udiv": 0x9AC10800,  # udiv x0, x0, x1
        }
        remainders = {
            # x2 = x0 / x1, then x0 = x0 - x2 * x1. C's % truncates toward
            # zero and keeps the dividend's sign, which is exactly what
            # sdiv/msub compute.
            "smod": (0x9AC10C02, 0x9B018040),  # sdiv x2,x0,x1; msub x0,x2,x1,x0
            "umod": (0x9AC10802, 0x9B018040),  # udiv x2,x0,x1; msub x0,x2,x1,x0
        }
        if expression.operator in remainders:
            words.extend(remainders[expression.operator])
            return
        try:
            words.append(instructions[expression.operator])
        except KeyError as error:
            raise ValueError(
                f"unknown ARM64 binary operation {expression.operator!r}"
            ) from error
        return
    if isinstance(expression, FloatToInt):
        _float_expression(words, expression.value, slot_base, refs, depth)
        if expression.signed:
            words.append(0x9E780000)  # fcvtzs x0, d0 (truncate toward zero)
        else:
            words.append(0x9E790000)  # fcvtzu x0, d0
        return
    if isinstance(expression, FloatBits):
        _float_expression(words, expression.value, slot_base, refs, depth)
        if expression.size == 8:
            words.append(0x9E660000)  # fmov x0, d0
        elif expression.size == 4:
            words.append(0x1E624000)  # fcvt s0, d0  (round to binary32)
            words.append(0x1E260000)  # fmov w0, s0  (zero-extends into x0)
        else:
            raise ValueError(f"unsupported ARM64 float bit width {expression.size}")
        return
    if isinstance(expression, FloatCompare):
        first, second = _two_floats(words, expression, slot_base, refs, depth)
        words.append(0x1E602000 | (second << 16) | (first << 5))  # fcmp
        condition = _float_condition_code(expression.operator)
        words.append(0x9A9F07E0 | ((condition ^ 1) << 12))  # cset x0, cond
        return
    if isinstance(expression, HeapLoad):
        instruction = _ARM64_LOADS.get((expression.size, bool(expression.signed)))
        if instruction is None:
            raise ValueError(f"unsupported ARM64 heap load size {expression.size}")
        home = _home(expression.address)
        if home is not None:
            words.append(
                _from_home(home, expression.size, bool(expression.signed), 0)
            )
            return
        base, scaled = _address(
            words, expression.address, expression.size, slot_base, refs, depth
        )
        words.append(instruction | (scaled << 10) | (base << 5))
        return
    raise TypeError(f"unknown ARM64 integer expression {type(expression).__name__}")


def _float_bits(value: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def _float_from_word_home(words: list[int], home: int) -> None:
    """fmov d0, x<home> - unless D0 was moved there the word before.

    A statement's value is put in a slot of its own and read back at once,
    and a slot that holds a word in one statement and a double in the next
    lives in an X register. D0 still holds what was just moved across.
    """

    if (
        words
        and words[-1] == 0x9E660000 | home  # fmov x<home>, d0
        and not (
            _WRITING.labelled[0] is words and _WRITING.labelled[1] == len(words)
        )
    ):
        return
    words.append(0x9E670000 | (home << 5))


def _float_expression(
    words: list[int],
    expression: FloatExpression,
    slot_base: int,
    refs: "_Refs | None" = None,
    depth: int = 0,
) -> None:
    """Place one IEEE-754 double expression in D0.

    `depth` is as in `_expression`: the waiting registers in use.
    """

    if isinstance(expression, ExternCall):
        if expression.result != "f64":
            raise ValueError(
                f"external call {expression.symbol} returns an integer word in "
                "X0, so its result is not a float expression"
            )
        _external_call(words, expression, slot_base, refs)  # result already in d0
        return
    home = _float_home(expression)
    if home is not None:
        words.append(0x1E604000 | (home << 5))  # fmov d0, d<home>
        return
    if isinstance(expression, FloatConstant):
        _float_constant(words, expression.value, 0)
        return
    if isinstance(expression, FloatLoad) and _WRITING.homes.get(expression.slot) is not None:
        _float_from_word_home(words, _WRITING.homes[expression.slot])
        return
    if isinstance(expression, FloatLoad):
        if not _follows(
            words, _float_slot_instruction(False, expression.slot, slot_base)
        ):
            words.extend(
                _float_slot_instruction(True, expression.slot, slot_base)
            )
        return
    if isinstance(expression, IntToFloat):
        _expression(words, expression.value, slot_base, refs, depth)
        if expression.signed:
            words.append(0x9E620000)  # scvtf d0, x0
        else:
            words.append(0x9E630000)  # ucvtf d0, x0
        return
    if isinstance(expression, BitsFloat):
        held = expression.value
        if isinstance(held, FloatBits) and held.size == expression.size == 4:
            # Rounded to a float, and nothing else.
            _float_expression(words, held.value, slot_base, refs, depth)
            words.append(0x1E624000)  # fcvt s0, d0
            words.append(0x1E22C000)  # fcvt d0, s0
            return
        if (
            isinstance(held, HeapLoad)
            and held.size == expression.size == 8
            and _home(held.address) is not None
        ):
            # A double that lives in a register: the bits, moved across.
            _float_from_word_home(words, _home(held.address))
            return
        if (
            isinstance(held, HeapLoad)
            and held.size == expression.size
            and held.size in (4, 8)
            and _home(held.address) is None
        ):
            # A double or a float in memory, read into the register it is
            # wanted in rather than through X0.
            base, scaled = _address(
                words, held.address, held.size, slot_base, refs, depth
            )
            if held.size == 8:
                words.append(0xFD400000 | (scaled << 10) | (base << 5))
            else:
                words.append(0xBD400000 | (scaled << 10) | (base << 5))
                words.append(0x1E22C000)  # fcvt d0, s0  (exact widening)
            return
        _expression(words, expression.value, slot_base, refs, depth)
        if expression.size == 8:
            words.append(0x9E670000)  # fmov d0, x0
        elif expression.size == 4:
            words.append(0x1E270000)  # fmov s0, w0
            words.append(0x1E22C000)  # fcvt d0, s0  (exact widening)
        else:
            raise ValueError(f"unsupported ARM64 float bit width {expression.size}")
        return
    if isinstance(expression, FloatUnary):
        _float_expression(words, expression.operand, slot_base, refs, depth)
        if expression.operator == "pos":
            return
        if expression.operator == "neg":
            words.append(0x1E614000)  # fneg d0, d0
            return
        # The C math functions that ARM64 implements as one instruction. No
        # library and no linker is involved: these ARE the operations.
        unary = {
            "sqrt": 0x1E61C000,  # fsqrt  d0, d0
            "abs": 0x1E60C000,  # fabs   d0, d0
            "floor": 0x1E654000,  # frintm d0, d0  (toward -inf)
            "ceil": 0x1E64C000,  # frintp d0, d0  (toward +inf)
            "trunc": 0x1E65C000,  # frintz d0, d0  (toward zero)
            # C round() breaks ties AWAY from zero, which is FRINTA, not
            # FRINTN (ties to even): round(2.5) is 3.0, not 2.0.
            "round": 0x1E664000,  # frinta d0, d0
        }
        if expression.operator in unary:
            words.append(unary[expression.operator])
            return
        raise ValueError(f"unknown ARM64 float unary operation {expression.operator!r}")
    if isinstance(expression, FloatBinary):
        first, second = _two_floats(words, expression, slot_base, refs, depth)
        instructions = {
            "add": 0x1E602800,  # fadd d0, d<first>, d<second>
            "sub": 0x1E603800,  # fsub
            "mul": 0x1E600800,  # fmul
            "div": 0x1E601800,  # fdiv
        }
        try:
            words.append(
                instructions[expression.operator] | (second << 16) | (first << 5)
            )
        except KeyError as error:
            raise ValueError(
                f"unknown ARM64 float binary operation {expression.operator!r}"
            ) from error
        return
    raise TypeError(f"unknown ARM64 float expression {type(expression).__name__}")


def _float_into_home(
    words: list[int], value, slot_base: int, refs, home: int
) -> None:
    """Work out a double and leave it in D<home>."""

    if isinstance(value, FloatBinary):
        # The last word written is the operation itself, into D0: have it
        # write where the value is going.
        _float_expression(words, value, slot_base, refs)
        words[-1] |= home
        return
    if isinstance(value, FloatConstant):
        _float_constant(words, value.value, home)
        return
    _float_expression(words, value, slot_base, refs)
    words.append(0x1E604000 | home)  # fmov d<home>, d0


def _heap_store(words: list[int], operation, slot_base: int, refs) -> None:
    """Write `operation.value` through `operation.address`.

    The address is worked out first, as it always was, unless it is a
    variable of this frame, which takes no working out at all.
    """

    instruction = _ARM64_STORES.get(operation.size)
    if instruction is None:
        raise ValueError(f"unsupported ARM64 heap store size {operation.size}")
    instruction &= ~(0x1F << 5)  # the table writes through X1
    value = _plain(operation.value)
    if _WRITING.float_homes and isinstance(operation.address, SlotAddress):
        float_home = _WRITING.float_homes.get(operation.address.slot)
        if float_home is not None:
            # Every write to such a slot is a whole double: that is what
            # put it in a D register.
            _float_into_home(words, value.value, slot_base, refs, float_home)
            return
    home = _home(operation.address)
    if home is not None:
        if isinstance(value, FloatBits) and value.size == operation.size == 8:
            _float_expression(words, value.value, slot_base, refs)
            words.append(0x9E660000 | home)  # fmov x<home>, d0
            return
        _expression(words, value, slot_base, refs)
        words.append(0xAA0003E0 | home)  # mov x<home>, x0
        return
    scaled = _in_this_frame(operation.address, operation.size, slot_base)
    if scaled is not None:
        if (
            isinstance(value, FloatBits)
            and value.size == operation.size
            and value.size in (4, 8)
        ):
            # A double or a float, written from the register it is in.
            _float_expression(words, value.value, slot_base, refs)
            if value.size == 8:
                words.append(0xFD000000 | (scaled << 10) | (29 << 5))
            else:
                words.append(0x1E624000)  # fcvt s0, d0  (round to binary32)
                words.append(0xBD000000 | (scaled << 10) | (29 << 5))
            return
        _expression(words, value, slot_base, refs)
        words.append(instruction | (scaled << 10) | (29 << 5))
        return
    # x0 = the address, less what `scaled` adds
    _base, scaled = _address(
        words, operation.address, operation.size, slot_base, refs, 0
    )
    if _leaf(value, slot_base):
        words.append(0xAA0003E1)  # mov x1, x0
        _leaf_into(words, value, slot_base, 0)
        words.append(instruction | (scaled << 10) | (1 << 5))
        return
    if _simple(value):
        words.append(0xAA0003E0 | _HELD[0])  # mov x10, x0
        _expression(words, value, slot_base, refs, 1)
        words.append(instruction | (scaled << 10) | (_HELD[0] << 5))
        return
    words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
    _expression(words, value, slot_base, refs)  # x0 = value
    words.extend((0xF94003E1, 0x910043FF))  # ldr x1,[sp]; add sp,#16
    words.append(instruction | (scaled << 10) | (1 << 5))


#: Where each pair of registers a callee keeps goes in a jump buffer:
#: (first, second, byte offset). X29 and X30 are the frame the `SetJump` is
#: in and the address that frame returns to.
_KEPT_PAIRS = ((19, 20, 0), (21, 22, 16), (23, 24, 32), (25, 26, 48),
               (27, 28, 64), (29, 30, 80))
_KEPT_FLOAT_PAIRS = ((8, 9, 112), (10, 11, 128), (12, 13, 144), (14, 15, 160))


def _stack_operation(words: list[int], operation, slot_base: int, refs) -> bool:
    """Encode the operations that move the stack pointer, or leave here.

    One encoding for every ARM64 platform: none of them asks the system for
    anything. False when `operation` is not one of them.
    """

    if isinstance(operation, SetStackPointer):
        _expression(words, operation.value, slot_base, refs)
        words.append(0x9100001F)  # mov sp, x0
        return True
    if isinstance(operation, SetJump):
        _expression(words, operation.buffer, slot_base, refs)
        for first, second, offset in _KEPT_PAIRS:
            # stp x<first>, x<second>, [x0, #offset]
            words.append(0xA9000000 | ((offset // 8) << 15) | (second << 10) | first)
        words.append(0x910003E1)  # mov x1, sp
        words.append(0xF9000001 | (12 << 10))  # str x1, [x0, #96]
        # adr x1, <the store below>: seven instructions on from this one.
        after = 7 * 4
        words.append(0x10000001 | ((after & 3) << 29) | ((after >> 2) << 5))
        words.append(0xF9000001 | (13 << 10))  # str x1, [x0, #104]
        for first, second, offset in _KEPT_FLOAT_PAIRS:
            # stp d<first>, d<second>, [x0, #offset]
            words.append(0x6D000000 | ((offset // 8) << 15) | (second << 10) | first)
        words.append(0xD2800000)  # mov x0, #0
        # A LongJump arrives here, with what it carries in x0.
        _store_slot(words, operation.dest_slot, slot_base)
        return True
    if isinstance(operation, LongJump):
        _expression(words, operation.value, slot_base, refs)
        words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
        _expression(words, operation.buffer, slot_base, refs)
        words.append(0xAA0003E1)  # mov x1, x0
        words.extend((0xF94003E0, 0x910043FF))  # ldr x0, [sp]; add sp, #16
        words.append(0xF100001F)  # cmp x0, #0
        words.append(0x9A801400)  # cinc x0, x0, eq
        for first, second, offset in _KEPT_PAIRS:
            # ldp x<first>, x<second>, [x1, #offset]
            words.append(
                0xA9400000 | ((offset // 8) << 15) | (second << 10) | (1 << 5) | first
            )
        words.append(0xF9400022 | (12 << 10))  # ldr x2, [x1, #96]
        words.append(0x9100005F)  # mov sp, x2
        words.append(0xF9400022 | (13 << 10))  # ldr x2, [x1, #104]
        for first, second, offset in _KEPT_FLOAT_PAIRS:
            # ldp d<first>, d<second>, [x1, #offset]
            words.append(
                0x6D400000 | ((offset // 8) << 15) | (second << 10) | (1 << 5) | first
            )
        words.append(0xD61F0040)  # br x2
        return True
    return False


def _condition(words: list[int], condition, slot_base: int, refs):
    """Work out a branch's condition; the branch is taken when it is false.

    A comparison sets the flags and the branch reads them, where it used to
    be turned into 0 or 1 and that tested against zero. `!x` branches when
    X0 is not zero. Returns what `_patch_branches` finishes: True for "X0 is
    zero", or the conditional-branch instruction itself, less its distance.
    """

    if isinstance(condition, IntCompare):
        _compare(words, condition, slot_base, refs, 0)
        # b.<the opposite condition>
        return 0x54000000 | (_condition_code(condition.operator) ^ 1)
    if isinstance(condition, FloatCompare):
        first, second = _two_floats(words, condition, slot_base, refs, 0)
        words.append(0x1E602000 | (second << 16) | (first << 5))  # fcmp
        # The opposite condition is the one with its low bit turned, and
        # that holds for a comparison with a NaN in it too: `a < b` is
        # false there and its opposite is taken.
        return 0x54000000 | (_float_condition_code(condition.operator) ^ 1)
    if isinstance(condition, IntUnary) and condition.operator == "not":
        _expression(words, condition.operand, slot_base, refs)
        return 0xB5000000  # cbnz x0
    _expression(words, condition, slot_base, refs)
    return True


def _patch_branches(
    words: list[int],
    labels: dict[str, int],
    branches: list[tuple[int, str, bool]],
) -> None:
    for instruction_index, target, conditional in branches:
        if target not in labels:
            raise ValueError(f"undefined native IR label {target!r}")
        distance = labels[target] - instruction_index
        if conditional:
            if not -(1 << 18) <= distance < (1 << 18):
                raise ValueError("ARM64 conditional branch is outside range")
            # cbz x0 unless `_condition` left another instruction to finish.
            template = 0xB4000000 if conditional is True else conditional
            words[instruction_index] = template | ((distance & 0x7FFFF) << 5)
        else:
            if not -(1 << 25) <= distance < (1 << 25):
                raise ValueError("ARM64 branch is outside range")
            words[instruction_index] = 0x14000000 | (distance & 0x3FFFFFF)


def _darwin_encode(
    module: Module, code_address: int, image_statics: bool = False
) -> tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]:
    return _encode(
        module,
        code_address,
        _DARWIN_SYSCALLS,
        image_statics=image_statics,
        # Measured rather than assumed: macOS hands the count and the vector
        # to the entry point in X0 and X1, for a static LC_UNIXTHREAD image as
        # well as for a dynamic one dyld calls like a C main. Linux is the
        # kernel that leaves them on the stack.
        entry_gets_registers=True,
    )


def encode_linux_extern(
    module: Module, code_address: int
) -> "tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]":
    """A linux module that may call symbols the loader binds.

    The same encoder as below, keeping what it already works out rather than
    dropping it: the call sites so the ELF writer can lay out a GOT, and the
    static sites so it can point them at the writable segment instead of a
    register a callback would find someone else's value in.
    """
    return _linux_encode(module, code_address, image_statics=True)


def _linux_encode(
    module: Module, code_address: int, image_statics: bool = False
) -> "tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]":
    return _encode(
        module,
        code_address,
        _LINUX_SYSCALLS,
        image_statics=image_statics,
    )


def encode_linux(module: Module, code_address: int) -> bytes:
    code, externs, _statics = _encode(
        module, code_address, _LINUX_SYSCALLS
    )
    if externs:
        raise ValueError("external symbol calls are not supported for linux-arm64")
    return code


def encode_darwin(module: Module, code_address: int) -> bytes:
    code, externs, _statics = _darwin_encode(module, code_address)
    if externs:
        raise ValueError(
            "external symbol calls require encode_darwin_extern and the dynamic "
            "Mach-O writer"
        )
    return code


def encode_darwin_extern(
    module: Module, code_address: int, image_statics: bool = True
) -> tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]:
    """Encode a darwin module that may call external (dyld-bound) symbols.

    Returns the ``.text`` bytes, the ordered extern GOT call sites so the
    dynamic Mach-O writer can lay out the ``__got`` slots and bind opcodes, and
    the static-address sites for it to point at ``__DATA``.

    Static storage goes in the image here rather than in a mapping reached
    through X28. An image that binds CPython can hand it a function to call -
    that is what a compiled closure is - and a callback entered from inside
    CPython's own frames finds CPython's value in that callee-saved register,
    not this program's.
    """
    return _darwin_encode(module, code_address, image_statics=image_statics)


def encode_windows(
    module: Module,
    code_address: int,
    imports: dict[str, int],
    image_statics: bool = False,
) -> "bytes | tuple[bytes, list[tuple[int, int]]]":
    """Encode calls through a Windows ARM64 import-address table.

    With ``image_statics`` the static base is not established at all: every
    reference to static storage is left as two words for the writer to fill in
    with ``adrp``/``add`` once the data section is placed, and the sites are
    returned alongside the code.

    That matters for the tier that drives CPython. The register form below
    keeps the base in X28 for the whole run, and an image that binds CPython
    can hand it a function to call - which is what a compiled closure is. A
    callback entered from inside CPython's own frames finds CPython's value in
    that callee-saved register, not this program's, and reads a static from
    wherever that happens to point.
    """
    slot_base = 16
    words: list[int] = [
        *_frame_sub(_frame_bytes(module.stack_slots, slot_base)),
        0x910003FD,  # mov x29, sp; stable variable base
    ]
    static_pending = module.static_bytes
    function_references: list[tuple[int, str]] = []
    string_references: list[tuple[int, bytes]] = []
    labels: dict[str, int] = {}
    branches: list[tuple[int, str, bool]] = []

    def call(symbol: str) -> None:
        index = len(words)
        words.extend((0, 0, 0xD63F0200))  # adrp x16; ldr x16, [x16,#off]; blr x16
        function_references.append((index, symbol))

    if static_pending and image_statics:
        # Placed in the image by the writer; nothing to reserve, and no
        # register to keep it in.
        static_pending = 0
    if static_pending:
        # VirtualAlloc(NULL, size, MEM_COMMIT|MEM_RESERVE, PAGE_READWRITE)
        # returns a zero-filled writable block, which is the initial value C
        # gives an object with static storage duration. Its base lives in x28
        # for the whole run; nothing else writes that register.
        words.extend(_mov(0, 0))
        words.extend(_mov(1, static_pending))
        words.extend(_mov(2, 0x3000))  # MEM_COMMIT | MEM_RESERVE
        words.extend(_mov(3, 4))  # PAGE_READWRITE
        call("VirtualAlloc")
        words.append(0xAA0003FC)  # mov x28, x0
        # A failed reservation returns NULL; writing a global through 0 would
        # be a wild store, so exit instead of running on.
        words.append(0xB50000BC)  # cbnz x28, +3 instructions
        words.extend(_mov(0, 3))
        call("ExitProcess")

    refs = _Refs(image_statics=image_statics)

    def emit(operations, slot_base: int, _epilogue=()) -> None:
        """Encode one body. Labels are body-local; imports are shared."""

        nonlocal labels, branches
        labels = {}
        branches = []
        for operation in operations:
            if _stack_operation(words, operation, slot_base, refs):
                continue
            if isinstance(operation, Return):
                if operation.value is not None:
                    _expression(words, operation.value, slot_base, refs)
                words.extend(_epilogue)
                continue
            if isinstance(operation, HeapInit):
                # VirtualAlloc(NULL, size, MEM_COMMIT|MEM_RESERVE, PAGE_READWRITE)
                # is Windows' equivalent of the anonymous mmap POSIX uses for
                # the arena: one reservation, zero-filled, never grown.
                words.extend(_mov(0, 0))
                words.extend(_mov(1, operation.size))
                words.extend(_mov(2, 0x3000))  # MEM_COMMIT | MEM_RESERVE
                words.extend(_mov(3, 4))  # PAGE_READWRITE
                call("VirtualAlloc")
                words.extend(_slot_instruction(False, operation.slot, slot_base))
                # A failed reservation returns NULL. Every later heap access
                # would then write through 0, so stop instead of running on.
                branch_at = len(words)
                words.append(0)  # cbnz x0, over the failure path
                words.extend(_mov(0, 3))
                call("ExitProcess")
                words[branch_at] = 0xB5000000 | (
                    ((len(words) - branch_at) & 0x7FFFF) << 5
                )
                continue
            if isinstance(operation, HeapAlloc):
                # Pure slot arithmetic, identical to the POSIX encoder: the
                # bump pointer moves and the old value is the allocation.
                _expression(words, operation.size, slot_base, refs)
                words.extend(
                    _slot_instruction(True, operation.bump_slot, slot_base, rt=1)
                )
                words.extend(
                    _slot_instruction(False, operation.dest_slot, slot_base, rt=1)
                )
                words.append(0x8B000020)  # add x0, x1, x0  (new bump)
                words.extend(_slot_instruction(False, operation.bump_slot, slot_base))
                continue
            if isinstance(operation, WriteRuntime):
                # Same WriteFile sequence the constant Write below uses; only
                # the buffer and count come from expressions rather than from
                # the image. They are spilled because GetStdHandle returns in
                # x0 and may clobber the argument registers.
                _expression(words, operation.length, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
                _expression(words, operation.address, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
                # -11 is STD_OUTPUT_HANDLE and -12 is STD_ERROR_HANDLE.
                words.extend(
                    _mov(0, (-11 if operation.fd == 1 else -12) & 0xFFFFFFFFFFFFFFFF)
                )
                call("GetStdHandle")
                words.extend((0xF94003E1, 0x910043FF))  # ldr x1,[sp]; add sp,#16
                words.extend((0xF94003E2, 0x910043FF))  # ldr x2,[sp]; add sp,#16
                # The count WriteFile stores needs room of its own: [sp] is
                # where a function keeps x29 and x30.
                words.append(_sub_sp(16))
                words.append(0x910003E3)  # mov x3, sp
                words.extend(_mov(4, 0))
                call("WriteFile")
                words.append(0x910043FF)  # add sp, sp, #16
                continue
            if isinstance(operation, AtomicCompare):
                _expression(words, operation.address, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
                _expression(words, operation.expected, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
                _expression(words, operation.value, slot_base, refs)
                words.append(0xAA0003E1)                # mov x1, x0
                words.extend((0xF94003E5, 0x910043FF))  # ldr x5,[sp]; add sp,#16
                words.extend((0xF94003E0, 0x910043FF))  # ldr x0,[sp]; add sp,#16
                words.extend(_atomic_compare_words(operation.size))
                words.extend(
                    _slot_instruction(False, operation.dest_slot, slot_base)
                )
                continue
            if isinstance(operation, AtomicSwap):
                _expression(words, operation.address, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
                _expression(words, operation.value, slot_base, refs)
                words.append(0xAA0003E1)                # mov x1, x0
                words.extend((0xF94003E0, 0x910043FF))  # ldr x0,[sp]; add sp,#16
                words.extend(_atomic_swap_words(operation.size))
                words.extend(
                    _slot_instruction(False, operation.dest_slot, slot_base)
                )
                continue
            if isinstance(operation, AtomicAdd):
                _expression(words, operation.address, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
                _expression(words, operation.value, slot_base, refs)
                words.append(0xAA0003E1)                # mov x1, x0
                words.extend((0xF94003E0, 0x910043FF))  # ldr x0,[sp]; add sp,#16
                words.extend(_atomic_add_words(operation.size))
                words.extend(
                    _slot_instruction(False, operation.dest_slot, slot_base)
                )
                continue
            if isinstance(operation, HeapStore):
                # Plain memory, not the arena: a C store through a pointer needs no
                # mmap, so it works on Windows exactly as it does on POSIX.
                _heap_store(words, operation, slot_base, refs)
                continue
            if isinstance(operation, Write):
                # STD_OUTPUT_HANDLE (-11) for fd 1, STD_ERROR_HANDLE (-12) for fd 2.
                words.extend(_mov(0, -11 if operation.fd == 1 else -12))
                call("GetStdHandle")
                string_index = len(words)
                # Two words: `adrp` then `add`. A single `adr` reaches about
                # a megabyte, and the literals of a large program sit further
                # away than that - which is where "arm64 literal is outside
                # ADR range" came from, on Windows only, because every other
                # target already used the pair.
                words.append(0)  # adrp x1, page(data)
                words.append(0)  # add  x1, x1, #offset-in-page
                string_references.append((string_index, operation.data))
                words.extend(_mov(2, len(operation.data)))
                # The count WriteFile stores needs room of its own: [sp] is
                # where a function keeps x29 and x30.
                words.append(_sub_sp(16))
                words.append(0x910003E3)  # mov x3, sp
                words.extend(_mov(4, 0))
                call("WriteFile")
                words.append(0x910043FF)  # add sp, sp, #16
            elif isinstance(operation, Store):
                _expression(words, operation.value, slot_base, refs)
                words.extend(_slot_instruction(False, operation.slot, slot_base))
            elif isinstance(operation, FloatStore):
                _float_expression(words, operation.value, slot_base, refs)
                words.extend(_float_slot_instruction(False, operation.slot, slot_base))
            elif isinstance(operation, Label):
                labels[operation.name] = len(words)
                _label_here(words)
            elif isinstance(operation, Jump):
                branches.append((len(words), operation.target, False))
                words.append(0)
            elif isinstance(operation, JumpIfFalse):
                finish = _condition(words, operation.condition, slot_base, refs)
                branches.append((len(words), operation.target, finish))
                words.append(0)
            elif isinstance(operation, Exit):
                words.extend(_mov(0, operation.status))
                call("ExitProcess")
            elif isinstance(operation, ExitValue):
                _expression(words, operation.value, slot_base, refs)
                call("ExitProcess")
            else:
                # Silently skipping an operation would produce an image that
                # runs and quietly does less than the program says.
                name = type(operation).__name__
                if name == "EntryArguments":
                    raise ValueError(
                        "sys.argv is POSIX only: the count and the vector come "
                        "from the kernel at entry, and Windows would need "
                        "GetCommandLineW and its UTF-16 strings instead"
                    )
                if name == "FileCall":
                    raise ValueError(
                        "native file access is POSIX only: it goes through the "
                        "open, read, write and close system calls, and Windows "
                        "would need CreateFile and its handles instead"
                    )
                raise ValueError(
                    f"{name} is not supported on Windows ARM64"
                )

        _patch_branches(words, labels, branches)

    emit(module.operations, slot_base)

    # Function bodies follow the entry point in the same .text, with each
    # bl displacement patched once every body's offset is known.
    offsets: dict[str, int] = {}
    for function in module.functions:
        if function.name in offsets:
            raise ValueError(f"duplicate native IR function {function.name!r}")
        offsets[function.name] = len(words)
        frame = _frame_bytes(function.stack_slots, 16, f"function {function.name!r}")
        words.extend(_frame_sub(frame))
        words.append(0xA9007BFD)  # stp x29, x30, [sp]
        words.append(0x910003FD)  # mov x29, sp
        for index in range(min(function.parameters, ARM64_ARGUMENT_REGISTERS)):
            words.extend(_slot_instruction(False, index, 16, index))
        for index in range(ARM64_ARGUMENT_REGISTERS, function.parameters):
            incoming = frame + (index - ARM64_ARGUMENT_REGISTERS) * 8
            words.extend(_frame_reference(incoming, 0xF9400000, 0))
            words.extend(_slot_instruction(False, index, 16))
        # E: SP may have moved: an array of run-time length lies below it.
        epilogue = (
            0x910003BF,  # mov sp, x29
            0xA9407BFD,  # ldp x29, x30, [sp]
            *_frame_add(frame),
            0xD65F03C0,  # ret
        )
        emit(function.operations, 16, epilogue)
        words.extend(epilogue)
    for instruction_index, name in refs.calls:
        if name not in offsets:
            raise ValueError(f"call to undefined native IR function {name!r}")
        distance = offsets[name] - instruction_index
        if not -(1 << 25) <= distance < (1 << 25):
            raise ValueError("Windows ARM64 call is outside branch range")
        words[instruction_index] = 0x94000000 | (distance & 0x3FFFFFF)
    for instruction_index, name in refs.addresses:
        if name not in offsets:
            raise ValueError(f"address taken of undefined function {name!r}")
        # Two words are reserved for this - see where `addresses` is
        # recorded - and every other target fills both with `adrp`/`add`.
        # This filled the first with a single `adr`, which reaches about a
        # megabyte, and left the second as a zero word: an invalid
        # instruction sitting in the middle of the code, waiting for a
        # program large enough to reach it.
        words[instruction_index], words[instruction_index + 1] = _adrp_add(
            0,
            code_address + instruction_index * 4,
            code_address + offsets[name] * 4,
        )
    image = bytearray(struct.pack(f"<{len(words)}I", *words))
    for instruction_index, symbol in (*function_references, *refs.externs):
        instruction_address = code_address + instruction_index * 4
        target = imports[symbol]
        page_delta = (target & ~0xFFF) - (instruction_address & ~0xFFF)
        pages = page_delta >> 12
        if not -(1 << 20) <= pages < (1 << 20):
            raise ValueError("Windows ARM64 import is outside ADRP range")
        encoded = pages & 0x1FFFFF
        adrp = 0x90000010 | ((encoded & 3) << 29) | (((encoded >> 2) & 0x7FFFF) << 5)
        page_offset = target & 0xFFF
        if page_offset & 7:
            raise ValueError("Windows ARM64 IAT entry is not 8-byte aligned")
        ldr = 0xF9400210 | ((page_offset // 8) << 10)
        struct.pack_into("<II", image, instruction_index * 4, adrp, ldr)
    for instruction_index, data in string_references:
        instruction_address = code_address + instruction_index * 4
        data_address = code_address + len(image)
        struct.pack_into(
            "<II",
            image,
            instruction_index * 4,
            *_adrp_add(1, instruction_address, data_address),
        )
        image.extend(data)
    for instruction_index, data, register in refs.strings:
        instruction_address = code_address + instruction_index * 4
        data_address = code_address + len(image)
        struct.pack_into(
            "<II",
            image,
            instruction_index * 4,
            *_adrp_add(register, instruction_address, data_address),
        )
        image.extend(data)
    if image_statics:
        # The writer needs the sites as well as the code: it is the only
        # thing that knows where the data section ends up.
        return bytes(image), [
            (index * 4, offset) for index, offset in refs.statics
        ]
    return bytes(image)


@dataclass(frozen=True, slots=True)
class _Syscalls:
    """The three kernel entry points the syscall encoders need."""

    write_number: int
    exit_number: int
    mmap_number: int
    mmap_flags: int
    svc: int
    #: open/read/close, and whether open takes a leading directory descriptor.
    #: Linux arm64 has no plain open at all, only openat, so the two kernels
    #: differ in arity and not just in numbering.
    #: None where the kernel has no such call. Not 0: `read` on linux-x86_64
    #: *is* syscall 0, and a falsy test read that as "not available" - which
    #: needed a special case for `read` alone, and would have needed another
    #: for every syscall that happens to be numbered zero somewhere.
    open_number: "int | None" = None
    read_number: "int | None" = None
    close_number: "int | None" = None
    open_takes_dirfd: bool = False
    #: Everything below is a file operation whose arguments are integers and
    #: pointers only - no kernel struct is read, because the layout of one
    #: differs between platforms and between architectures, and py2bin can run
    #: a binary for exactly one of them here. `stat` is deliberately absent
    #: for that reason; what needs it is refused instead.
    lseek_number: "int | None" = None
    mkdir_number: "int | None" = None
    rmdir_number: "int | None" = None
    unlink_number: "int | None" = None
    rename_number: "int | None" = None
    access_number: "int | None" = None
    #: Linux arm64 has no legacy path syscalls at all - only the `*at` forms,
    #: which take a leading directory descriptor, and which fold rmdir into
    #: unlinkat with a flag. So the kernels differ in arity and in count, not
    #: just in numbering.
    paths_take_dirfd: bool = False
    #: Darwin reports a failed syscall by setting the carry flag and leaving a
    #: positive errno behind; Linux returns -errno. A small positive number is
    #: a perfectly good file descriptor, so the two cannot be told apart by the
    #: value and the flag has to be read.
    errors_use_carry: bool = False

    @property
    def register(self) -> int:
        """The register the kernel reads the syscall number from."""

        return 8 if self.svc == 0xD4000001 else 16


_DARWIN_SYSCALLS = _Syscalls(
    write_number=4,
    exit_number=1,
    mmap_number=197,
    mmap_flags=0x1002,  # MAP_ANON | MAP_PRIVATE
    svc=0xD4001001,
    open_number=5,
    read_number=3,
    close_number=6,
    # BSD numbers, which macOS keeps from its 4.4BSD ancestry.
    lseek_number=199,
    mkdir_number=136,
    rmdir_number=137,
    unlink_number=10,
    rename_number=128,
    access_number=33,
    errors_use_carry=True,
)

#: Linux arm64 is a "new" architecture: no legacy path syscalls at all, only
#: the `*at` forms, and rmdir is unlinkat with a flag. So the two kernels
#: differ in arity and in count, not just in numbering.
_LINUX_SYSCALLS = _Syscalls(
    write_number=64,
    exit_number=94,  # exit_group: a program that ends takes its threads along
    mmap_number=222,
    mmap_flags=0x22,
    svc=0xD4000001,
    open_number=56,   # openat
    read_number=63,
    close_number=57,
    open_takes_dirfd=True,
    lseek_number=62,
    mkdir_number=34,   # mkdirat
    rmdir_number=35,   # unlinkat with AT_REMOVEDIR
    unlink_number=35,  # unlinkat
    rename_number=38,  # renameat
    access_number=48,  # faccessat
    paths_take_dirfd=True,
)


def _file_call_shape(operation, system) -> tuple[int, tuple]:
    """The syscall number and the argument list the kernel expects."""

    numbers = {
        "open": system.open_number,
        "read": system.read_number,
        "write": system.write_number,
        "close": system.close_number,
        "lseek": system.lseek_number,
        "mkdir": system.mkdir_number,
        "rmdir": system.rmdir_number,
        "unlink": system.unlink_number,
        "rename": system.rename_number,
        "access": system.access_number,
    }
    number = numbers.get(operation.kind)
    if number is None:
        raise ValueError(
            f"file operation {operation.kind!r} is not available on this target"
        )
    arguments = operation.arguments
    if operation.kind == "open" and system.open_takes_dirfd:
        # AT_FDCWD, so a relative path is resolved against the working
        # directory exactly as plain open() would resolve it.
        arguments = (IntConstant(-100), *arguments)
    elif system.paths_take_dirfd and operation.kind in _AT_FORMS:
        # The same AT_FDCWD, and for rmdir the flag that makes unlinkat
        # remove a directory rather than a name.
        if operation.kind == "rmdir":
            arguments = (IntConstant(-100), *arguments, IntConstant(0x200))
        elif operation.kind == "unlink":
            arguments = (IntConstant(-100), *arguments, IntConstant(0))
        elif operation.kind == "rename":
            old, new = arguments
            arguments = (IntConstant(-100), old, IntConstant(-100), new)
        else:
            arguments = (IntConstant(-100), *arguments)
    return number, arguments


#: The operations linux-arm64 spells with a leading directory descriptor.
_AT_FORMS = frozenset({"mkdir", "rmdir", "unlink", "rename", "access"})


def _emit_operations(
    words: list[int],
    operations: list,
    slot_base: int,
    refs: _Refs,
    system: _Syscalls,
    *,
    in_function: bool,
    entry_frame: int = 0,
    entry_gets_registers: bool = False,
) -> None:
    """Encode one straight-line operation list into ``words``.

    ``slot_base`` is the byte offset of stack slot 0 from X29, which differs
    between the entry point (0) and a called function (16, because the saved
    frame pointer and link register sit at the bottom of its frame).
    """

    syscall_register = system.register
    labels: dict[str, int] = {}
    branches: list[tuple[int, str, bool]] = []
    for operation in operations:
        if _stack_operation(words, operation, slot_base, refs):
            continue
        if isinstance(operation, HeapInit):
            # x0=addr=0, x1=len, x2=prot RW=3, x3=flags, x4=fd=-1, x5=off=0
            words.extend(_mov(0, 0))
            words.extend(_mov(1, operation.size))
            words.extend(_mov(2, 3))
            words.extend(_mov(3, system.mmap_flags))
            words.extend(_mov(4, (-1) & 0xFFFFFFFFFFFFFFFF))
            words.extend(_mov(5, 0))
            words.extend(_mov(syscall_register, system.mmap_number))
            words.append(system.svc)
            words.extend(_slot_instruction(False, operation.slot, slot_base))
            continue
        if isinstance(operation, HeapAlloc):
            _expression(words, operation.size, slot_base, refs)  # x0 = size
            words.extend(_slot_instruction(True, operation.bump_slot, slot_base, rt=1))
            _store_slot(words, operation.dest_slot, slot_base, 1)
            words.append(0x8B000020)  # add x0, x1, x0  (new bump)
            words.extend(_slot_instruction(False, operation.bump_slot, slot_base))
            continue
        if isinstance(operation, AtomicCompare):
            _expression(words, operation.address, slot_base, refs)
            words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
            _expression(words, operation.expected, slot_base, refs)
            words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
            _expression(words, operation.value, slot_base, refs)
            words.append(0xAA0003E1)                # mov x1, x0
            words.extend((0xF94003E5, 0x910043FF))  # ldr x5,[sp]; add sp,#16
            words.extend((0xF94003E0, 0x910043FF))  # ldr x0,[sp]; add sp,#16
            words.extend(_atomic_compare_words(operation.size))
            _store_slot(words, operation.dest_slot, slot_base)
            continue
        if isinstance(operation, AtomicSwap):
            _expression(words, operation.address, slot_base, refs)
            words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
            _expression(words, operation.value, slot_base, refs)
            words.append(0xAA0003E1)                # mov x1, x0
            words.extend((0xF94003E0, 0x910043FF))  # ldr x0,[sp]; add sp,#16
            words.extend(_atomic_swap_words(operation.size))
            _store_slot(words, operation.dest_slot, slot_base)
            continue
        if isinstance(operation, AtomicAdd):
            _expression(words, operation.address, slot_base, refs)
            words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
            _expression(words, operation.value, slot_base, refs)
            words.append(0xAA0003E1)                # mov x1, x0
            words.extend((0xF94003E0, 0x910043FF))  # ldr x0,[sp]; add sp,#16
            words.extend(_atomic_add_words(operation.size))
            _store_slot(words, operation.dest_slot, slot_base)
            continue
        if isinstance(operation, HeapStore):
            _heap_store(words, operation, slot_base, refs)
            continue
        if isinstance(operation, EntryArguments):
            if in_function:
                raise ValueError(
                    "the process arguments can only be read at the entry point"
                )
            if entry_gets_registers:
                # The loader called this like a C main, so the count and the
                # vector are still in the first two argument registers - the
                # prologue only touched SP and X29.
                words.extend(_slot_instruction(False, operation.count_slot, 0, rt=0))
                words.extend(_slot_instruction(False, operation.vector_slot, 0, rt=1))
            else:
                # The kernel left them on the stack: the count where SP pointed
                # at entry, the vector directly above it. The prologue has
                # already moved SP down by one frame, so that address is
                # X29 plus the frame.
                words.extend(_mov(0, entry_frame))
                words.append(0x8B0003A0)  # add x0, x29, x0
                words.append(0xF9400001)  # ldr x1, [x0]
                words.extend(_slot_instruction(False, operation.count_slot, 0, rt=1))
                words.append(0x91002000)  # add x0, x0, #8
                words.extend(_slot_instruction(False, operation.vector_slot, 0, rt=0))
            continue
        if isinstance(operation, FileCall):
            number, arguments = _file_call_shape(operation, system)
            # Every argument is computed and spilled before any register is
            # loaded, because computing one can use every scratch register.
            for argument in arguments:
                _expression(words, argument, slot_base, refs)
                words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
            for index in reversed(range(len(arguments))):
                words.extend(
                    (0xF94003E0 | index, 0x910043FF)  # ldr xN,[sp]; add sp,#16
                )
            words.extend(_mov(syscall_register, number))
            words.append(system.svc)
            if system.errors_use_carry:
                # csneg x0, x0, x0, cc: keep the answer while the carry is
                # clear, negate it when it is set, so every target leaves
                # -errno behind and the caller has one thing to test.
                words.append(0xDA803400)
            _store_slot(words, operation.dest_slot, slot_base)
            continue
        if isinstance(operation, WriteRuntime):
            _expression(words, operation.length, slot_base, refs)  # x0 = length
            words.extend((_sub_sp(16), 0xF90003E0))  # str x0, [sp]
            _expression(words, operation.address, slot_base, refs)  # x0 = address
            words.append(0xAA0003E1)  # mov x1, x0  (buf)
            words.extend((0xF94003E2, 0x910043FF))  # ldr x2,[sp]; add sp,#16
            words.extend(_mov(0, operation.fd))
            words.extend(_mov(syscall_register, system.write_number))
            words.append(system.svc)
            continue
        if isinstance(operation, Write):
            words.extend(_mov(0, operation.fd))
            adr_index = len(words)
            words.extend((0, 0))
            refs.strings.append((adr_index, operation.data, 1))
            words.extend(_mov(2, len(operation.data)))
            words.extend(_mov(syscall_register, system.write_number))
            words.append(system.svc)
        elif isinstance(operation, Store):
            _expression(words, operation.value, slot_base, refs)
            _store_slot(words, operation.slot, slot_base)
        elif isinstance(operation, FloatStore) and (
            _WRITING.float_homes.get(operation.slot) is not None
        ):
            _float_into_home(
                words, operation.value, slot_base, refs,
                _WRITING.float_homes[operation.slot],
            )
        elif isinstance(operation, FloatStore):
            _float_expression(words, operation.value, slot_base, refs)
            if _WRITING.homes.get(operation.slot) is not None:
                words.append(0x9E660000 | _WRITING.homes[operation.slot])  # fmov x<home>, d0
            else:
                words.extend(
                    _float_slot_instruction(False, operation.slot, slot_base)
                )
        elif isinstance(operation, Label):
            labels[operation.name] = len(words)
            _label_here(words)
        elif isinstance(operation, Jump):
            branches.append((len(words), operation.target, False))
            words.append(0)
        elif isinstance(operation, JumpIfFalse):
            finish = _condition(words, operation.condition, slot_base, refs)
            branches.append((len(words), operation.target, finish))
            words.append(0)
        elif isinstance(operation, Exit):
            words.extend(_mov(0, operation.status))
            words.extend(_mov(syscall_register, system.exit_number))
            words.append(system.svc)
        elif isinstance(operation, ExitValue):
            _expression(words, operation.value, slot_base, refs)
            words.extend(_mov(syscall_register, system.exit_number))
            words.append(system.svc)
        elif isinstance(operation, Return):
            if not in_function:
                raise ValueError(
                    "a native IR Return is only legal inside a Function body"
                )
            if operation.value is not None:
                _expression(words, operation.value, slot_base, refs)  # x0 = result
            branches.append((len(words), _EPILOGUE, False))
            words.append(0)
        else:
            raise TypeError(f"unknown ARM64 operation {type(operation).__name__}")
    if in_function:
        labels[_EPILOGUE] = len(words)
    _patch_branches(words, labels, branches)


def _emit_function(
    words: list[int], function: Function, refs: _Refs, system: _Syscalls
) -> None:
    """Encode one callable body with a real AAPCS64 frame.

    The frame is a single fixed allocation holding the saved ``x29``/``x30``
    pair at its base and the function's stack slots above them, so slot 0 lives
    at ``[x29, #16]``. Building the frame with one ``sub sp`` and saving the
    pair at offset 0 (rather than the more familiar pre-indexed ``stp``) keeps
    the layout identical for a two-slot frame and a 32 KiB one: the pre-indexed
    form's 7-bit immediate cannot reach past 504 bytes, and a C function with a
    local array routinely needs more than that.
    """

    if function.parameters > function.stack_slots:
        raise ValueError(
            f"ARM64 function {function.name!r} has fewer stack slots than parameters"
        )
    homes, float_homes = (
        _homes_for(function.operations, function.parameters)
        if function.register_homes
        else ({}, {})
    )
    # What the caller had in those registers is kept above the slots, one
    # cell for each, and put back before returning.
    kept = sorted(set(homes.values()))
    kept_floats = sorted(set(float_homes.values()))
    frame = _frame_bytes(
        function.stack_slots + len(kept) + len(kept_floats),
        16,
        f"function {function.name!r}",
    )
    words.extend(_frame_sub(frame))
    words.append(0xA9007BFD)  # stp x29, x30, [sp]   (save the CALLER's frame)
    words.append(0x910003FD)  # mov x29, sp
    for cell, register in enumerate(kept):
        words.extend(
            _slot_instruction(False, function.stack_slots + cell, 16, register)
        )
    for cell, register in enumerate(kept_floats, len(kept)):
        # str d<register>, [cell]
        words.extend(
            _frame_reference(
                16 + (function.stack_slots + cell) * 8, 0xFD000000, register
            )
        )
    for index in range(min(function.parameters, ARM64_ARGUMENT_REGISTERS)):
        if index in homes:
            words.append(0xAA0003E0 | (index << 16) | homes[index])  # mov
            continue
        if index in float_homes:
            # A double arrives as its bits, in an X register like any other
            # argument: fmov d<home>, x<index>
            words.append(0x9E670000 | (index << 5) | float_homes[index])
            continue
        # Spill the incoming argument registers into the slots the body reads.
        words.extend(_slot_instruction(False, index, 16, rt=index))
    # Arguments past the eighth arrived in memory, immediately above this
    # frame: the caller left them at its own sp, which is x29 + frame here.
    for index in range(ARM64_ARGUMENT_REGISTERS, function.parameters):
        incoming = frame + (index - ARM64_ARGUMENT_REGISTERS) * 8
        if index in homes:
            words.extend(_frame_reference(incoming, 0xF9400000, homes[index]))
            continue
        if index in float_homes:
            words.extend(
                _frame_reference(incoming, 0xFD400000, float_homes[index])
            )
            continue
        words.extend(_frame_reference(incoming, 0xF9400000, 0))  # ldr x0, [x29, #in]
        words.extend(_slot_instruction(False, index, 16))
    _WRITING.homes.clear()
    _WRITING.homes.update(homes)
    _WRITING.float_homes.clear()
    _WRITING.float_homes.update(float_homes)
    try:
        _emit_operations(
            words, function.operations, 16, refs, system, in_function=True
        )
    finally:
        _WRITING.homes.clear()
        _WRITING.float_homes.clear()
    # Epilogue. SP is restored from X29 rather than adjusted, so the frame is
    # sound even though the expression encoder pushes and pops SP freely.
    for cell, register in enumerate(kept):
        words.extend(
            _slot_instruction(True, function.stack_slots + cell, 16, register)
        )
    for cell, register in enumerate(kept_floats, len(kept)):
        words.extend(
            _frame_reference(
                16 + (function.stack_slots + cell) * 8, 0xFD400000, register
            )
        )
    words.append(0x910003BF)  # mov sp, x29
    words.append(0xA9407BFD)  # ldp x29, x30, [sp]
    words.extend(_frame_add(frame))
    words.append(0xD65F03C0)  # ret


def _emit_static_block(words: list[int], size: int, system: _Syscalls) -> None:
    """Establish the module's static storage block in X28, or exit.

    The block is a single anonymous read-write mapping, so it is zero-filled by
    the kernel -- which is exactly the initial value C gives an object with
    static storage duration and no initializer -- and it outlives every stack
    frame. Its address goes in X28 and stays there for the whole run.

    The mapping is checked rather than assumed. A failed ``mmap`` returns a
    small errno on Darwin and a negative ``-errno`` on Linux, and both readings
    are rejected here: writing a global through a base of 12 would be a wild
    store, and this compiler exits instead of running on wrongly.
    """

    if size <= 0:
        return
    words.extend(_mov(0, 0))  # addr: let the kernel choose
    words.extend(_mov(1, size))  # length
    words.extend(_mov(2, 3))  # PROT_READ | PROT_WRITE
    words.extend(_mov(3, system.mmap_flags))
    words.extend(_mov(4, (-1) & 0xFFFFFFFFFFFFFFFF))  # fd
    words.extend(_mov(5, 0))  # offset
    words.extend(_mov(system.register, system.mmap_number))
    words.append(system.svc)
    failure = [
        *_mov(0, 71),  # EX_OSERR: the mapping this image needs was refused
        *_mov(system.register, system.exit_number),
        system.svc,
    ]
    # cmp x0, #0 / b.le failure -- catches Linux's negative -errno.
    words.append(0xF100001F)
    words.append(0x5400000D | ((3 & 0x7FFFF) << 5))  # b.le +3 words
    # cmp x0, #1, lsl #12 / b.hs ok -- catches Darwin's small positive errno.
    words.append(0xF140041F)
    words.append(0x54000002 | (((len(failure) + 1) & 0x7FFFF) << 5))  # b.hs ok
    words.extend(failure)
    words.append(0xAA0003E0 | _STATIC_BASE)  # mov x28, x0


def _encode(
    module: Module,
    code_address: int,
    system: "_Syscalls",
    entry_gets_registers: bool = False,
    image_statics: bool = False,
) -> tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]:
    """Encode a module to ARM64 machine code.

    Returns the ``.text`` bytes, the extern GOT call sites as
    ``(byte_offset_in_text, symbol)`` pairs (empty unless the module contains
    ``ExternCall`` operations, which only the darwin dynamic path allows), and
    the static-address sites as ``(byte_offset_in_text, static offset)`` pairs
    (empty unless ``image_statics`` puts static storage in the image).
    """
    entry_frame = _frame_bytes(module.stack_slots)
    words: list[int] = list(_frame_sub(entry_frame))
    words.append(0x910003FD)  # mov x29, sp
    operations = list(module.operations)
    refs = _Refs(image_statics=image_statics)
    if operations and isinstance(operations[0], EntryArguments):
        # Before the static mapping, whose mmap answers in X0 and would
        # overwrite the count this is here to keep.
        _emit_operations(
            words,
            operations[:1],
            0,
            refs,
            system,
            in_function=False,
            entry_frame=entry_frame,
            entry_gets_registers=entry_gets_registers,
        )
        operations = operations[1:]
    if not image_statics:
        # Statics in the image need no mapping and no base register: their
        # address is part of the image's own layout.
        _emit_static_block(words, module.static_bytes, system)
    _WRITING.homes.clear()
    _WRITING.float_homes.clear()
    if module.register_homes:
        # Read from every operation, the arguments' own included: a slot the
        # entry writes by number is one that has to stay in the frame. The
        # entry point does not return - it ends in an exit - so what its
        # caller had in these registers is never wanted back.
        homes, float_homes = _homes_for(module.operations, 0)
        _WRITING.homes.update(homes)
        _WRITING.float_homes.update(float_homes)
    try:
        _emit_operations(
            words,
            operations,
            0,
            refs,
            system,
            in_function=False,
            entry_frame=entry_frame,
            entry_gets_registers=entry_gets_registers,
        )
    finally:
        _WRITING.homes.clear()
        _WRITING.float_homes.clear()
    offsets: dict[str, int] = {}
    for function in module.functions:
        if function.name in offsets:
            raise ValueError(f"duplicate native IR function {function.name!r}")
        offsets[function.name] = len(words)
        _emit_function(words, function, refs, system)
    for instruction_index, name in refs.calls:
        if name not in offsets:
            raise ValueError(f"call to undefined native IR function {name!r}")
        distance = offsets[name] - instruction_index
        if not -(1 << 25) <= distance < (1 << 25):
            raise ValueError("ARM64 call is outside branch range")
        words[instruction_index] = 0x94000000 | (distance & 0x3FFFFFF)
    for instruction_index, name in refs.addresses:
        if name not in offsets:
            raise ValueError(
                f"address taken of undefined native IR function {name!r}"
            )
        # Both halves are PC-relative, so the image may still be slid: ADRP
        # works in pages and a slide is page-aligned.
        adrp, add = _adrp_add(
            0,
            code_address + instruction_index * 4,
            code_address + offsets[name] * 4,
        )
        words[instruction_index] = adrp
        words[instruction_index + 1] = add
    externs = [(index * 4, symbol) for index, symbol in refs.externs]
    statics = [(index * 4, offset) for index, offset in refs.statics]
    image = bytearray(struct.pack(f"<{len(words)}I", *words))
    for instruction_index, data, register in refs.strings:
        instruction_address = code_address + instruction_index * 4
        data_address = code_address + len(image)
        struct.pack_into(
            "<II",
            image,
            instruction_index * 4,
            *_adrp_add(register, instruction_address, data_address),
        )
        image.extend(data)
    return bytes(image), externs, statics
