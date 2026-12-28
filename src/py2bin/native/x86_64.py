from __future__ import annotations

import dataclasses
import struct

from .ir import (
    BitsFloat,
    CStringConstant,
    Call,
    Function,
    FunctionAddress,
    ExternCall,
    GlobalAddress,
    IndirectCall,
    Return,
    Exit,
    ExitValue,
    FloatBinary,
    FloatBits,
    FloatCompare,
    FloatConstant,
    FloatExpression,
    FloatLoad,
    FloatStore,
    FloatToInt,
    FloatUnary,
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
    IntExpression,
    IntLoad,
    IntToFloat,
    IntUnary,
    Jump,
    JumpIfFalse,
    Label,
    Module,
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
    is_float_expression,
)


# Loads widen into RAX exactly as the C integer conversions require; stores
# touch only the low bytes of the destination object.
_X86_LOADS = {
    (8, False): b"\x48\x8b\x00",  # mov   rax, [rax]
    (8, True): b"\x48\x8b\x00",
    (4, False): b"\x8b\x00",  # mov   eax, [rax]   (zero-extends)
    (4, True): b"\x48\x63\x00",  # movsxd rax, dword [rax]
    (2, False): b"\x0f\xb7\x00",  # movzx eax, word [rax]
    (2, True): b"\x48\x0f\xbf\x00",  # movsx rax, word [rax]
    (1, False): b"\x0f\xb6\x00",  # movzx eax, byte [rax]
    (1, True): b"\x48\x0f\xbe\x00",  # movsx rax, byte [rax]
}
_X86_STORES = {
    8: b"\x48\x89\x01",  # mov [rcx], rax
    4: b"\x89\x01",  # mov [rcx], eax
    2: b"\x66\x89\x01",  # mov [rcx], ax
    1: b"\x88\x01",  # mov [rcx], al
}


@dataclasses.dataclass
class _X86Refs:
    """Fixups collected while encoding: call sites and function addresses.

    Both are PC-relative and can only be resolved once every body's offset in
    .text is known, exactly like the existing branch patcher.
    """

    calls: list = dataclasses.field(default_factory=list)
    addresses: list = dataclasses.field(default_factory=list)
    #: Integer argument registers: six under System V, four under Microsoft x64.
    registers: int = 6
    #: Bytes the caller reserves below the stack arguments. Microsoft x64
    #: requires 32 so a callee can spill rcx-r9; System V has none.
    shadow: int = 0
    #: `(offset_of_disp32, symbol)` for each `call *disp32(%rip)` through the
    #: GOT, filled in by the Mach-O writer once __DATA is placed.
    externs: list = dataclasses.field(default_factory=list)
    #: `(offset_of_disp32, static_offset)` for each `lea disp32(%rip)`.
    statics: list = dataclasses.field(default_factory=list)
    #: True when static storage lives in the image rather than in a mapping
    #: whose base sits in a register - see `encode_darwin_extern`.
    image_statics: bool = False
    #: Emits the call instruction for an extern symbol, when the platform
    #: binds by import table rather than through a GOT the writer patches.
    extern_call: object = None
    #: `(offset_of_disp32, bytes)` for a C string used as a value. The bytes
    #: are laid down after the code and the displacement patched to reach them,
    #: which is what the operation-level string mechanism already does.
    strings: list = dataclasses.field(default_factory=list)


def _mov_imm32(register_opcode: bytes, value: int) -> bytes:
    return b"\x48\xc7" + register_opcode + struct.pack("<I", value & 0xFFFFFFFF)


def _sub_stack(amount: int) -> bytes:
    if amount <= 0:
        return b""
    if amount <= 0x7F:
        return b"\x48\x83\xec" + bytes((amount,))
    return b"\x48\x81\xec" + struct.pack("<I", amount)


#: The 32 bytes above the return address that a Microsoft x64 callee owns and
#: may write to whenever it likes. The caller reserves them; a call made
#: without them lets the callee write over whatever is there, and inside a
#: function body what is there is that function's own first four slots.
#:
#: Written at each call rather than once in the frame because the frame a
#: function gets is exactly its locals - `_frame_bytes(slots, 0)` - and every
#: other call site here already does the same thing for the same reason.
_SHADOW = b"\x48\x83\xec\x20"    # sub rsp, 32
_UNSHADOW = b"\x48\x83\xc4\x20"  # add rsp, 32


def _frame_bytes(stack_slots: int, base: int = 0, owner: str = "this module") -> int:
    check_stack_slots(stack_slots, owner)
    variable_bytes = (stack_slots * 8 + 15) & ~15
    return base + variable_bytes


def _expression(
    code: bytearray,
    expression: IntExpression,
    slot_base: int,
    refs: "_X86Refs | None" = None,
) -> None:
    """Place one signed 64-bit native integer expression in RAX."""

    if isinstance(expression, IntConstant):
        code.extend(b"\x48\xb8" + struct.pack("<Q", expression.value & 0xFFFFFFFFFFFFFFFF))
        return
    if isinstance(expression, IntLoad):
        displacement = slot_base + expression.slot * 8
        code.extend(b"\x48\x8b\x85" + struct.pack("<i", displacement))
        return
    if isinstance(expression, SlotAddress):
        displacement = slot_base + expression.slot * 8
        code.extend(b"\x48\x8d\x85" + struct.pack("<i", displacement))  # lea rax,[rbp+d]
        return
    if isinstance(expression, StackPointer):
        code.extend(b"\x48\x89\xe0")  # mov rax, rsp
        return
    if isinstance(expression, IntUnary):
        _expression(code, expression.operand, slot_base, refs)
        if expression.operator == "pos":
            return
        if expression.operator == "neg":
            code.extend(b"\x48\xf7\xd8")
            return
        if expression.operator == "invert":
            code.extend(b"\x48\xf7\xd0")
            return
        if expression.operator == "not":
            code.extend(b"\x48\x85\xc0\x0f\x94\xc0\x48\x0f\xb6\xc0")
            return
        raise ValueError(f"unknown x86-64 unary operation {expression.operator!r}")
    if isinstance(expression, (IntBinary, IntCompare)):
        _expression(code, expression.left, slot_base, refs)
        # A 16-byte spill, not "push rax": System V requires rsp % 16 == 0
        # at every call, and a call in the right operand would otherwise
        # run with rsp misaligned by 8.
        code.extend(b"\x48\x83\xec\x10\x48\x89\x04\x24")  # sub rsp,16; mov [rsp],rax
        _expression(code, expression.right, slot_base, refs)
        code.extend(b"\x48\x89\xc1")  # mov rcx, rax
        code.extend(b"\x48\x8b\x04\x24\x48\x83\xc4\x10")  # mov rax,[rsp]; add rsp,16
        if isinstance(expression, IntBinary):
            instructions = {
                "add": b"\x48\x01\xc8",
                "sub": b"\x48\x29\xc8",
                "mul": b"\x48\x0f\xaf\xc1",
                "and": b"\x48\x21\xc8",
                "or": b"\x48\x09\xc8",
                "xor": b"\x48\x31\xc8",
                "lshift": b"\x48\xd3\xe0",  # shl rax, cl
                "rshift": b"\x48\xd3\xf8",  # sar rax, cl (arithmetic)
                "urshift": b"\x48\xd3\xe8",  # shr rax, cl (logical)
                # cqo/xor sets up the 128-bit dividend; the quotient lands in
                # rax and the remainder in rdx, so % is one extra move.
                "sdiv": b"\x48\x99\x48\xf7\xf9",  # cqo; idiv rcx
                "udiv": b"\x48\x31\xd2\x48\xf7\xf1",  # xor rdx,rdx; div rcx
                "smod": b"\x48\x99\x48\xf7\xf9\x48\x89\xd0",  # ...; mov rax, rdx
                "umod": b"\x48\x31\xd2\x48\xf7\xf1\x48\x89\xd0",
            }
            instruction = instructions.get(expression.operator)
            if instruction is None:
                raise ValueError(
                    f"unknown x86-64 binary operation {expression.operator!r}"
                )
            code.extend(instruction)
            return
        conditions = {
            "eq": 0x94,  # sete
            "ne": 0x95,  # setne
            "lt": 0x9C,  # setl
            "le": 0x9E,  # setle
            "gt": 0x9F,  # setg
            "ge": 0x9D,  # setge
            "ult": 0x92,  # setb
            "ule": 0x96,  # setbe
            "ugt": 0x97,  # seta
            "uge": 0x93,  # setae
        }
        condition = conditions.get(expression.operator)
        if condition is None:
            raise ValueError(
                f"unknown x86-64 comparison {expression.operator!r}"
            )
        code.extend(b"\x48\x39\xc8\x0f" + bytes((condition,)) + b"\xc0\x48\x0f\xb6\xc0")
        return
    if isinstance(expression, FloatToInt):
        _float_expression(code, expression.value, slot_base, refs)
        if expression.signed:
            code.extend(b"\xf2\x48\x0f\x2c\xc0")  # cvttsd2si rax, xmm0 (toward zero)
            return
        # There is no unsigned convert on SSE2. Values below 2**63 go through
        # the signed instruction unchanged; the rest have 2**63 subtracted
        # first (exactly, since 2**63 is a power of two) and the sign bit put
        # back afterwards. Skipping this makes every C conversion of a double
        # above 2**63 to an unsigned 64-bit type saturate to 0x8000000000000000.
        code.extend(b"\x48\xb8" + struct.pack("<Q", 0x43E0000000000000))  # mov rax, 2**63
        code.extend(b"\x66\x48\x0f\x6e\xc8")  # movq xmm1, rax
        code.extend(b"\x66\x0f\x2e\xc1")  # ucomisd xmm0, xmm1
        code.extend(b"\x73\x07")  # jae +7 (past the small-value path)
        code.extend(b"\xf2\x48\x0f\x2c\xc0")  # cvttsd2si rax, xmm0
        code.extend(b"\xeb\x16")  # jmp +22 (past the large-value path)
        code.extend(b"\xf2\x0f\x5c\xc1")  # subsd xmm0, xmm1
        code.extend(b"\xf2\x48\x0f\x2c\xc0")  # cvttsd2si rax, xmm0
        code.extend(b"\x48\xb9" + struct.pack("<Q", 0x8000000000000000))  # mov rcx, sign
        code.extend(b"\x48\x31\xc8")  # xor rax, rcx
        return
    if isinstance(expression, FloatBits):
        _float_expression(code, expression.value, slot_base, refs)
        if expression.size == 8:
            code.extend(b"\x66\x48\x0f\x7e\xc0")  # movq rax, xmm0
        elif expression.size == 4:
            code.extend(b"\xf2\x0f\x5a\xc0")  # cvtsd2ss xmm0, xmm0
            code.extend(b"\x66\x0f\x7e\xc0")  # movd eax, xmm0 (zero-extends)
        else:
            raise ValueError(f"unsupported x86-64 float bit width {expression.size}")
        return
    if isinstance(expression, FloatCompare):
        _float_expression(code, expression.left, slot_base, refs)
        code.extend(b"\x48\x83\xec\x10\xf2\x0f\x11\x04\x24")  # sub rsp,16; movsd [rsp],xmm0
        _float_expression(code, expression.right, slot_base, refs)
        code.extend(b"\xf2\x0f\x10\xc8")  # movsd xmm1, xmm0  (right operand)
        code.extend(b"\xf2\x0f\x10\x04\x24\x48\x83\xc4\x10")  # movsd xmm0,[rsp]; add rsp,16
        # UCOMISD reports "unordered" (either operand NaN) as ZF=PF=CF=1, which
        # is indistinguishable from equality on ZF and CF alone. C requires
        # every relational operator to be false for an unordered pair, so the
        # orderings are taken with the operands swapped -- SETA/SETAE are false
        # when CF is set -- and equality also tests PF.
        operator = expression.operator
        if operator in {"lt", "le"}:
            code.extend(b"\x66\x0f\x2e\xc8")  # ucomisd xmm1, xmm0
        else:
            code.extend(b"\x66\x0f\x2e\xc1")  # ucomisd xmm0, xmm1
        if operator == "eq":
            code.extend(b"\x0f\x94\xc0")  # sete  al   (ZF=1)
            code.extend(b"\x0f\x9b\xc1")  # setnp cl   (ordered)
            code.extend(b"\x20\xc8")  # and al, cl
        elif operator == "ne":
            code.extend(b"\x0f\x95\xc0")  # setne al  (ZF=0)
            code.extend(b"\x0f\x9a\xc1")  # setp  cl  (unordered)
            code.extend(b"\x08\xc8")  # or al, cl
        elif operator in {"lt", "gt"}:
            code.extend(b"\x0f\x97\xc0")  # seta  al  (CF=0 and ZF=0)
        elif operator in {"le", "ge"}:
            code.extend(b"\x0f\x93\xc0")  # setae al  (CF=0)
        else:
            raise ValueError(
                f"unknown x86-64 float comparison {expression.operator!r}"
            )
        code.extend(b"\x48\x0f\xb6\xc0")  # movzx rax, al
        return
    if isinstance(expression, HeapLoad):
        _expression(code, expression.address, slot_base, refs)  # rax = address
        instruction = _X86_LOADS.get((expression.size, bool(expression.signed)))
        if instruction is None:
            raise ValueError(f"unsupported x86-64 heap load size {expression.size}")
        code.extend(instruction)
        return
    if isinstance(expression, Call):
        if refs is None:
            raise ValueError("x86-64 calls need the function-aware encoder")
        _direct_call(code, expression, slot_base, refs)
        return
    if isinstance(expression, IndirectCall):
        if refs is None:
            raise ValueError("x86-64 calls need the function-aware encoder")
        _indirect_call_x86(code, expression, slot_base, refs)
        return
    if isinstance(expression, FunctionAddress):
        if refs is None:
            raise ValueError("x86-64 calls need the function-aware encoder")
        # lea rax, [rip+rel32]: PC-relative, so the image may still be slid.
        code.extend(b"\x48\x8d\x05\x00\x00\x00\x00")
        refs.addresses.append((len(code) - 4, expression.name))
        return
    if isinstance(expression, CStringConstant):
        if refs is None:
            raise TypeError(
                "x86-64 C-string constants require the darwin dynamic encoder"
            )
        # lea rax, [rip+disp32] to the bytes, which are placed after the code.
        code.extend(b"\x48\x8d\x05\x00\x00\x00\x00")
        refs.strings.append((len(code) - 4, expression.data))
        return
    if isinstance(expression, ExternCall):
        if expression.result == "f64":
            raise ValueError(
                f"external call {expression.symbol} returns a double in XMM0, "
                "so its result is not an integer expression"
            )
        _external_call(code, expression, slot_base, refs)
        return
    if isinstance(expression, GlobalAddress):
        if refs is not None and refs.image_statics:
            # lea rax, [rip+disp32]. PC-relative and register-free, so it
            # reads the same object whoever's frame called this function.
            # A register-held base cannot promise that once foreign code can
            # call in: r15 is callee-saved, which means that while CPython's
            # frame is live r15 is CPython's.
            code.extend(b"\x48\x8d\x05\x00\x00\x00\x00")
            refs.statics.append((len(code) - 4, expression.offset))
            return
        # The static block's base lives in r15 for the whole run.
        code.extend(b"\x4c\x89\xf8")  # mov rax, r15
        if expression.offset:
            code.extend(b"\x48\x05" + struct.pack("<i", expression.offset))
        return
    raise TypeError(f"unknown x86-64 integer expression {type(expression).__name__}")


def _float_bits(value: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def _float_expression(
    code: bytearray,
    expression: FloatExpression,
    slot_base: int,
    refs: "_X86Refs | None" = None,
) -> None:
    """Place one IEEE-754 double expression in XMM0."""

    if isinstance(expression, ExternCall):
        if expression.result != "f64":
            raise ValueError(
                f"external call {expression.symbol} returns an integer word in "
                "RAX, so its result is not a float expression"
            )
        # Both conventions this file emits - System V and Microsoft x64 -
        # return a double in xmm0, so the call leaves it where this wants
        # it. Only the arm64 encoder had this arm; a C program calling a
        # double-returning import stopped here with an internal error.
        _external_call(code, expression, slot_base, refs)
        return
    if isinstance(expression, FloatConstant):
        code.extend(b"\x48\xb8" + struct.pack("<Q", _float_bits(expression.value)))
        code.extend(b"\x66\x48\x0f\x6e\xc0")  # movq xmm0, rax
        return
    if isinstance(expression, FloatLoad):
        displacement = slot_base + expression.slot * 8
        code.extend(b"\xf2\x0f\x10\x85" + struct.pack("<i", displacement))  # movsd xmm0,[rbp+disp]
        return
    if isinstance(expression, IntToFloat):
        _expression(code, expression.value, slot_base, refs)
        if expression.signed:
            code.extend(b"\xf2\x48\x0f\x2a\xc0")  # cvtsi2sd xmm0, rax
            return
        # SSE2 has no unsigned convert either. A non-negative value goes
        # straight through; otherwise the value is halved (keeping the low bit
        # as a sticky bit so round-to-nearest still sees it) and the result
        # doubled, which is exact.
        code.extend(b"\x48\x85\xc0")  # test rax, rax
        code.extend(b"\x78\x07")  # js +7 (to the negative path)
        code.extend(b"\xf2\x48\x0f\x2a\xc0")  # cvtsi2sd xmm0, rax
        code.extend(b"\xeb\x16")  # jmp +22 (past the negative path)
        code.extend(b"\x48\x89\xc1")  # mov rcx, rax
        code.extend(b"\x48\xd1\xe9")  # shr rcx, 1
        code.extend(b"\x48\x83\xe0\x01")  # and rax, 1
        code.extend(b"\x48\x09\xc1")  # or rcx, rax
        code.extend(b"\xf2\x48\x0f\x2a\xc1")  # cvtsi2sd xmm0, rcx
        code.extend(b"\xf2\x0f\x58\xc0")  # addsd xmm0, xmm0
        return
    if isinstance(expression, BitsFloat):
        held = expression.value
        if isinstance(held, FloatBits) and held.size == expression.size == 4:
            # Rounded to a float, and nothing else.
            _float_expression(code, held.value, slot_base, refs)
            code.extend(b"\xf2\x0f\x5a\xc0")  # cvtsd2ss xmm0, xmm0
            code.extend(b"\xf3\x0f\x5a\xc0")  # cvtss2sd xmm0, xmm0
            return
        _expression(code, expression.value, slot_base, refs)
        if expression.size == 8:
            code.extend(b"\x66\x48\x0f\x6e\xc0")  # movq xmm0, rax
        elif expression.size == 4:
            code.extend(b"\x66\x0f\x6e\xc0")  # movd xmm0, eax
            code.extend(b"\xf3\x0f\x5a\xc0")  # cvtss2sd xmm0, xmm0 (exact)
        else:
            raise ValueError(f"unsupported x86-64 float bit width {expression.size}")
        return
    if isinstance(expression, FloatUnary):
        _float_expression(code, expression.operand, slot_base, refs)
        if expression.operator == "pos":
            return
        if expression.operator == "sqrt":
            code.extend(b"\xf2\x0f\x51\xc0")  # sqrtsd xmm0, xmm0
            return
        if expression.operator == "abs":
            # Clear the sign bit through the integer register file, which needs
            # no constant pool.
            code.extend(b"\x66\x48\x0f\x7e\xc0")  # movq rax, xmm0
            code.extend(b"\x48\x0f\xba\xf0\x3f")  # btr rax, 63
            code.extend(b"\x66\x48\x0f\x6e\xc0")  # movq xmm0, rax
            return
        # roundsd has no ties-away-from-zero mode, so C round() is not a
        # single instruction here and is rejected by the front end.
        rounding = {"floor": 1, "ceil": 2, "trunc": 3}
        if expression.operator in rounding:
            # roundsd xmm0, xmm0, imm8 (SSE4.1, universal on x86-64 since 2008)
            code.extend(b"\x66\x0f\x3a\x0b\xc0" + bytes((rounding[expression.operator],)))
            return
        if expression.operator == "neg":
            code.extend(b"\x66\x48\x0f\x7e\xc0")  # movq rax, xmm0
            code.extend(b"\x48\xb9" + struct.pack("<Q", 0x8000000000000000))  # mov rcx, sign bit
            code.extend(b"\x48\x31\xc8")  # xor rax, rcx
            code.extend(b"\x66\x48\x0f\x6e\xc0")  # movq xmm0, rax
            return
        raise ValueError(f"unknown x86-64 float unary operation {expression.operator!r}")
    if isinstance(expression, FloatBinary):
        _float_expression(code, expression.left, slot_base, refs)
        code.extend(b"\x48\x83\xec\x10\xf2\x0f\x11\x04\x24")  # sub rsp,16; movsd [rsp],xmm0
        _float_expression(code, expression.right, slot_base, refs)
        code.extend(b"\xf2\x0f\x10\xc8")  # movsd xmm1, xmm0  (right operand)
        code.extend(b"\xf2\x0f\x10\x04\x24\x48\x83\xc4\x10")  # movsd xmm0,[rsp]; add rsp,16
        instructions = {
            "add": b"\xf2\x0f\x58\xc1",  # addsd xmm0, xmm1
            "sub": b"\xf2\x0f\x5c\xc1",  # subsd xmm0, xmm1
            "mul": b"\xf2\x0f\x59\xc1",  # mulsd xmm0, xmm1
            "div": b"\xf2\x0f\x5e\xc1",  # divsd xmm0, xmm1
        }
        instruction = instructions.get(expression.operator)
        if instruction is None:
            raise ValueError(
                f"unknown x86-64 float binary operation {expression.operator!r}"
            )
        code.extend(instruction)
        return
    raise TypeError(f"unknown x86-64 float expression {type(expression).__name__}")


def _patch_branches(
    code: bytearray,
    labels: dict[str, int],
    patches: list[tuple[int, str]],
) -> None:
    for position, target in patches:
        if target not in labels:
            raise ValueError(f"undefined native IR label {target!r}")
        displacement = labels[target] - (position + 4)
        struct.pack_into("<i", code, position, displacement)



# --- System V AMD64 calls ----------------------------------------------------
#
# Integer and pointer arguments go in rdi, rsi, rdx, rcx, r8, r9 and the result
# comes back in rax. rsp must be a multiple of 16 immediately before every
# call, which is why every spill in this backend moves rsp by 16.

X86_ARGUMENT_REGISTERS = 6

# mov <reg>, [rsp] for each argument register, in order.
_LOAD_ARGUMENT = (
    b"\x48\x8b\x3c\x24",  # rdi
    b"\x48\x8b\x34\x24",  # rsi
    b"\x48\x8b\x14\x24",  # rdx
    b"\x48\x8b\x0c\x24",  # rcx
    b"\x4c\x8b\x04\x24",  # r8
    b"\x4c\x8b\x0c\x24",  # r9
)
#: `lock xadd [rcx], rax` - add rax to the word at [rcx] and leave what was
#: there in rax, as one step no other processor can see half of. The `lock`
#: prefix is the whole of the difference between an allocator two threads may
#: share and one they may not.
_LOCK_XADD = b"\xf0\x48\x0f\xc1\x01"

#: `xchg [rcx], rax`. No `lock` prefix: an exchange with a memory operand is
#: locked whether or not one is written, which is the one place on x86 where
#: that is true and worth saying rather than leaving to be wondered about.
_XCHG = b"\x48\x87\x01"

#: And each on a word of that many bytes: the prefix, the operand's width and
#: the opcode's low bit are where the width is written.
_LOCK_XADDS = {
    8: _LOCK_XADD, 4: b"\xf0\x0f\xc1\x01",
    2: b"\xf0\x66\x0f\xc1\x01", 1: b"\xf0\x0f\xc0\x01",
}
_XCHGS = {8: _XCHG, 4: b"\x87\x01", 2: b"\x66\x87\x01", 1: b"\x86\x01"}

#: `lock cmpxchg [rcx], rdx`: rdx is written where rax is what is there, and
#: rax is what was there either way.
_LOCK_CMPXCHGS = {
    8: b"\xf0\x48\x0f\xb1\x11", 4: b"\xf0\x0f\xb1\x11",
    2: b"\xf0\x66\x0f\xb1\x11", 1: b"\xf0\x0f\xb0\x11",
}

_SPILL = b"\x48\x83\xec\x10\x48\x89\x04\x24"  # sub rsp,16; mov [rsp],rax
# mov <reg>, [rsp + disp32] for each argument register, in order.
#: `mov <argument register>, [rsp+disp32]`, in System V's order.
_LOAD_ARGUMENT_AT = (
    b"\x48\x8b\xbc\x24",  # rdi
    b"\x48\x8b\xb4\x24",  # rsi
    b"\x48\x8b\x94\x24",  # rdx
    b"\x48\x8b\x8c\x24",  # rcx
    b"\x4c\x8b\x84\x24",  # r8
    b"\x4c\x8b\x8c\x24",  # r9
)
#: The same, in Microsoft x64's order, which is a different order and not just
#: a shorter one. Taking the first four of the System V table would put the
#: first argument in rdi, where a Windows callee reads rcx - so the callee gets
#: whatever happened to be in rcx, and every value is off by two registers.
_LOAD_ARGUMENT_AT_MS = (
    b"\x48\x8b\x8c\x24",  # rcx
    b"\x48\x8b\x94\x24",  # rdx
    b"\x4c\x8b\x84\x24",  # r8
    b"\x4c\x8b\x8c\x24",  # r9
)
_DROP = b"\x48\x83\xc4\x10"  # add rsp, 16


def _push_arguments(
    code: bytearray,
    arguments,
    slot_base: int,
    refs: "_X86Refs",
) -> int:
    """Evaluate arguments left to right and deliver them in the ABI registers.

    Each result is spilled as it is computed, because evaluating a later
    argument would otherwise clobber rax, and a later argument may itself
    contain a call. The spills are unwound in reverse so each value lands in
    its own register.
    """

    count = len(arguments)
    registers = refs.registers
    shadow = refs.shadow
    # Which convention, by how many registers it hands arguments in. Microsoft
    # x64 takes four and System V six, and they disagree about which four.
    loads = _LOAD_ARGUMENT_AT_MS if registers == 4 else _LOAD_ARGUMENT_AT
    for argument in arguments:
        _expression(code, argument, slot_base, refs)
        code.extend(_SPILL)
    # Cell for argument i sits at [rsp + (count - 1 - i) * 16].
    overflow = max(0, count - registers)
    area = ((overflow * 8 + shadow) + 15) & ~15
    if area:
        code.extend(b"\x48\x81\xec" + struct.pack("<I", area))  # sub rsp, area
        for index in range(registers, count):
            source = area + (count - 1 - index) * 16
            destination = shadow + (index - registers) * 8
            # mov r11, [rsp+src]; mov [rsp+dst], r11   (r11 is caller-saved and
            # is not an argument register in either convention)
            code.extend(b"\x4c\x8b\x9c\x24" + struct.pack("<I", source))
            code.extend(b"\x4c\x89\x9c\x24" + struct.pack("<I", destination))
    for index in range(min(count, registers)):
        offset = area + (count - 1 - index) * 16
        code.extend(loads[index] + struct.pack("<I", offset))
    return area + count * 16


def _direct_call(
    code: bytearray, expression, slot_base: int, refs: "_X86Refs"
) -> None:
    allocated = _push_arguments(code, expression.arguments, slot_base, refs)
    code.extend(b"\xe8\x00\x00\x00\x00")  # call rel32, patched after layout
    refs.calls.append((len(code) - 4, expression.name))
    if allocated:
        code.extend(b"\x48\x81\xc4" + struct.pack("<I", allocated))


#: System V AMD64 integer argument registers, and the `mov reg,[rsp]` that
#: reloads each from the spill slot the argument was evaluated into.
_SYSV_INTEGER_RELOAD = (
    b"\x48\x8b\x3c\x24",  # rdi
    b"\x48\x8b\x34\x24",  # rsi
    b"\x48\x8b\x14\x24",  # rdx
    b"\x48\x8b\x0c\x24",  # rcx
    b"\x4c\x8b\x04\x24",  # r8
    b"\x4c\x8b\x0c\x24",  # r9
)


def _external_call(
    code: bytearray, expression, slot_base: int, refs: "_X86Refs | None"
) -> None:
    """Emit the call to a dynamically bound symbol in whichever convention
    the encoder is for; the result is in rax, or in xmm0 for an "f64"."""

    if refs is None:
        raise TypeError(
            "x86-64 external calls require the darwin or windows encoder"
        )
    if refs.extern_call is not None:
        # Microsoft x64: four registers by position, 32 bytes of shadow.
        _external_call_windows(code, expression, slot_base, refs, refs.extern_call)
    else:
        _external_call_x86(code, expression, slot_base, refs)


def _external_call_x86(
    code: bytearray, expression, slot_base: int, refs: "_X86Refs"
) -> None:
    """Emit a System V AMD64 call to a dynamically bound external symbol.

    Like AAPCS64, System V allocates the integer and the vector registers from
    two INDEPENDENT counters: the first pointer goes in rdi however many
    doubles precede it, and the first double goes in xmm0 however many words
    precede it. `ldexp(double, int)` is the smallest call that shows it.

    `al` carries the number of vector registers used. Only a variadic callee
    reads it, and a non-variadic one ignores it, so it is always set rather
    than reasoned about - getting it wrong for a variadic callee costs a crash
    inside the callee's register save area, a long way from the cause.
    """

    plan: list[tuple[bool, int]] = []
    integers = floats = 0
    for argument in expression.arguments:
        if is_float_expression(argument):
            plan.append((True, floats))
            floats += 1
        else:
            plan.append((False, integers))
            integers += 1
    if integers > 6 or floats > 8:
        raise ValueError(
            "x86-64 external calls support at most 6 integer and 8 float "
            "arguments; there is no stack-argument path"
        )
    # Each argument is evaluated and spilled before any register is loaded, so
    # that evaluating a later one cannot clobber an earlier one's register.
    # Sixteen bytes a time keeps rsp 16-aligned, which is what the ABI requires
    # at the point of the call.
    for argument, (is_float, _register) in zip(expression.arguments, plan):
        if is_float:
            _float_expression(code, argument, slot_base, refs)  # -> xmm0
            code.extend(b"\x48\x83\xec\x10")          # sub rsp, 16
            code.extend(b"\xf2\x0f\x11\x04\x24")     # movsd [rsp], xmm0
        else:
            _expression(code, argument, slot_base, refs)   # -> rax
            code.extend(b"\x48\x83\xec\x10")          # sub rsp, 16
            code.extend(b"\x48\x89\x04\x24")          # mov [rsp], rax
    for is_float, register in reversed(plan):
        if is_float:
            # movsd xmm<n>, [rsp]
            code.extend(b"\xf2\x0f\x10" + bytes((0x04 | (register << 3), 0x24)))
        else:
            code.extend(_SYSV_INTEGER_RELOAD[register])
        code.extend(b"\x48\x83\xc4\x10")              # add rsp, 16
    code.extend(b"\xb0" + bytes((floats,)))              # mov al, <vector count>
    code.extend(b"\xff\x15\x00\x00\x00\x00")        # call *disp32(rip)
    refs.externs.append((len(code) - 4, expression.symbol))


class _WindowsStatics(list):
    """Records a `lea` site and resolves it against the image's static block."""

    def __init__(self, patches, base: int) -> None:
        super().__init__()
        self._patches, self._base = patches, base

    def append(self, site) -> None:
        position, offset = site
        self._patches.append((position, self._base + offset))


#: Microsoft x64 argument registers, by POSITION rather than by kind. This is
#: where it parts company with System V: the second argument is rdx or xmm1
#: according to its own type, never "the first integer" - so a double followed
#: by a pointer puts the pointer in rdx, not in rcx. Past the fourth there is
#: no register at all and the argument is written into the caller's frame.
#: movq <integer register>, xmm<n>. A variadic callee reads a double out of
#: the integer register, so every float argument goes in both. The source is
#: xmm<n> and not xmm0: the reload above puts each argument in the register
#: its own position names, and three of these four named xmm0 whatever had
#: been loaded - so a second float argument to an imported function was sent
#: the first one's value.
_MS_FLOAT_TO_INTEGER = (
    b"\x66\x48\x0f\x7e\xc1",  # movq rcx, xmm0
    b"\x66\x48\x0f\x7e\xca",  # movq rdx, xmm1
    b"\x66\x49\x0f\x7e\xd0",  # movq r8,  xmm2
    b"\x66\x49\x0f\x7e\xd9",  # movq r9,  xmm3
)

#: mov <integer register>, [rsp+disp32], by argument position.
_MS_INTEGER_FROM_STACK = (
    b"\x48\x8b\x8c\x24",  # rcx
    b"\x48\x8b\x94\x24",  # rdx
    b"\x4c\x8b\x84\x24",  # r8
    b"\x4c\x8b\x8c\x24",  # r9
)

#: movsd xmm<n>, [rsp+disp32], by argument position.
_MS_FLOAT_FROM_STACK = (
    b"\xf2\x0f\x10\x84\x24",  # xmm0
    b"\xf2\x0f\x10\x8c\x24",  # xmm1
    b"\xf2\x0f\x10\x94\x24",  # xmm2
    b"\xf2\x0f\x10\x9c\x24",  # xmm3
)

#: mov rax, [rsp+disp32] and mov [rsp+disp32], rax - how an argument past the
#: fourth is carried from where it was worked out to where the callee reads
#: it. Eight bytes either way, whether it is a pointer or a double: the cell
#: is the same size and the bits are the same bits.
_MS_TAKE = b"\x48\x8b\x84\x24"
_MS_PUT = b"\x48\x89\x84\x24"


def _external_call_windows(
    code: bytearray, expression, slot_base: int, refs: "_X86Refs", call
) -> None:
    """Emit a Microsoft x64 call to a symbol bound through the import table."""

    arguments = expression.arguments
    # Each argument is worked out and parked in a cell of its own, in order,
    # before any of them is put where the call wants it. Working one out can
    # take a call of its own, and a call clobbers exactly the registers this
    # would have been holding.
    for argument in arguments:
        if is_float_expression(argument):
            _float_expression(code, argument, slot_base, refs)
            code.extend(b"\x48\x83\xec\x10")        # sub rsp, 16
            code.extend(b"\xf2\x0f\x11\x04\x24")   # movsd [rsp], xmm0
        else:
            _expression(code, argument, slot_base, refs)
            code.extend(b"\x48\x83\xec\x10")
            code.extend(b"\x48\x89\x04\x24")        # mov [rsp], rax
    parked = 16 * len(arguments)

    # What the call needs below rsp: the 32 bytes of shadow space a callee may
    # spill rcx-r9 into - reserved by the caller, released by the caller, and
    # not optional even when the callee takes no arguments at all - and then
    # one eight-byte cell for each argument past the fourth. Rounded up to 16
    # so that rsp is still 16-byte aligned when the call pushes its return
    # address, which is what the ABI asks and what SSE in the callee needs.
    outgoing = 32 + 8 * max(0, len(arguments) - 4)
    outgoing = (outgoing + 15) & ~15
    code.extend(b"\x48\x81\xec" + struct.pack("<I", outgoing))  # sub rsp, imm32

    # Argument `position` was parked at [rsp + outgoing + (last - position)*16],
    # because they were pushed in order and the stack grows down.
    last = len(arguments) - 1
    for position in range(len(arguments) - 1, 3, -1):
        code.extend(_MS_TAKE + struct.pack("<I", outgoing + (last - position) * 16))
        code.extend(_MS_PUT + struct.pack("<I", 32 + (position - 4) * 8))
    for position in range(min(4, len(arguments)) - 1, -1, -1):
        where = struct.pack("<I", outgoing + (last - position) * 16)
        if is_float_expression(arguments[position]):
            code.extend(_MS_FLOAT_FROM_STACK[position] + where)
            code.extend(_MS_FLOAT_TO_INTEGER[position])
        else:
            code.extend(_MS_INTEGER_FROM_STACK[position] + where)

    call(expression.symbol)
    code.extend(b"\x48\x81\xc4" + struct.pack("<I", outgoing + parked))


def _indirect_call_x86(
    code: bytearray, expression, slot_base: int, refs: "_X86Refs"
) -> None:
    # The target is evaluated first and pinned, so a target expression with a
    # side effect happens exactly once and cannot be clobbered by an argument.
    _expression(code, expression.target, slot_base, refs)
    code.extend(_SPILL)
    allocated = _push_arguments(code, expression.arguments, slot_base, refs)
    # The target's own cell sits just above everything the arguments allocated.
    code.extend(b"\x4c\x8b\x9c\x24" + struct.pack("<I", allocated))  # mov r11,[rsp+n]
    # Then the call, and only afterwards the release - the same order a direct
    # call uses, and for a reason that only shows with more arguments than
    # there are registers: everything past the sixth is passed *in that area*,
    # so giving it back first handed the callee whatever was below the stack
    # pointer. Six or fewer had nothing there to lose, which is why this went
    # unseen: a call through a table with seven arguments answered with
    # rubbish and said nothing.
    code.extend(b"\x41\xff\xd3")  # call r11
    if allocated:
        code.extend(b"\x48\x81\xc4" + struct.pack("<I", allocated))
    code.extend(b"\x48\x83\xc4\x10")  # add rsp, 16  (release the target cell)



# mov <arg register>, rax is not needed; parameters arrive in the ABI
# registers and are stored straight into the frame's first slots.
_STORE_PARAMETER = (
    b"\x48\x89\xb8",  # mov [rax+disp32], rdi  -- rewritten below per slot
)



@dataclasses.dataclass
class _Syscalls86:
    write_number: int
    exit_number: int
    mmap_number: int
    mmap_flags: int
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
    #: Darwin sets the carry flag and returns a positive errno; Linux returns
    #: -errno. A small positive number is a valid descriptor, so the flag is
    #: what distinguishes them.
    errors_use_carry: bool = False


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


def _stack_operation(code: bytearray, operation, slot_base: int, refs) -> bool:
    """Encode the operations that move the stack pointer, or leave here.

    One encoding for every x86-64 platform: none of them asks the system for
    anything. The registers kept are those either convention has a callee
    keep - RDI and RSI are Windows', and cost nothing elsewhere. False when
    `operation` is not one of them.
    """

    if isinstance(operation, SetStackPointer):
        _expression(code, operation.value, slot_base, refs)
        code.extend(b"\x48\x89\xc4")  # mov rsp, rax
        return True
    if isinstance(operation, SetJump):
        _expression(code, operation.buffer, slot_base, refs)
        code.extend(b"\x48\x89\x18")      # mov [rax], rbx
        code.extend(b"\x48\x89\x68\x08")  # mov [rax+8], rbp
        code.extend(b"\x48\x89\x60\x10")  # mov [rax+16], rsp
        code.extend(b"\x4c\x89\x60\x18")  # mov [rax+24], r12
        code.extend(b"\x4c\x89\x68\x20")  # mov [rax+32], r13
        code.extend(b"\x4c\x89\x70\x28")  # mov [rax+40], r14
        code.extend(b"\x4c\x89\x78\x30")  # mov [rax+48], r15
        code.extend(b"\x48\x89\x78\x38")  # mov [rax+56], rdi
        code.extend(b"\x48\x89\x70\x40")  # mov [rax+64], rsi
        # lea rcx, [rip+6]: the store below, past the two instructions between.
        code.extend(b"\x48\x8d\x0d" + struct.pack("<i", 6))
        code.extend(b"\x48\x89\x48\x48")  # mov [rax+72], rcx
        code.extend(b"\x31\xc0")          # xor eax, eax
        # A LongJump arrives here, with what it carries in rax.
        displacement = slot_base + operation.dest_slot * 8
        code.extend(b"\x48\x89\x85" + struct.pack("<i", displacement))
        return True
    if isinstance(operation, LongJump):
        _expression(code, operation.value, slot_base, refs)
        code.extend(b"\x50")  # push rax
        _expression(code, operation.buffer, slot_base, refs)
        code.extend(b"\x48\x89\xc1")  # mov rcx, rax
        code.extend(b"\x58")  # pop rax
        code.extend(b"\x48\x85\xc0")  # test rax, rax
        code.extend(b"\x75\x05")  # jnz over the next instruction
        code.extend(b"\xb8\x01\x00\x00\x00")  # mov eax, 1
        code.extend(b"\x48\x8b\x19")      # mov rbx, [rcx]
        code.extend(b"\x48\x8b\x69\x08")  # mov rbp, [rcx+8]
        code.extend(b"\x48\x8b\x61\x10")  # mov rsp, [rcx+16]
        code.extend(b"\x4c\x8b\x61\x18")  # mov r12, [rcx+24]
        code.extend(b"\x4c\x8b\x69\x20")  # mov r13, [rcx+32]
        code.extend(b"\x4c\x8b\x71\x28")  # mov r14, [rcx+40]
        code.extend(b"\x4c\x8b\x79\x30")  # mov r15, [rcx+48]
        code.extend(b"\x48\x8b\x79\x38")  # mov rdi, [rcx+56]
        code.extend(b"\x48\x8b\x71\x40")  # mov rsi, [rcx+64]
        code.extend(b"\xff\x61\x48")      # jmp [rcx+72]
        return True
    return False


def _emit_x86_operations(
    code: bytearray,
    operations,
    slot_base: int,
    refs: "_X86Refs",
    pending_strings: list,
    system: "_Syscalls86",
) -> None:
    """Encode one body's operations. Labels are body-local; strings are shared."""

    labels: dict[str, int] = {}
    branches: list[tuple[int, str]] = []
    for operation in operations:
        if _stack_operation(code, operation, slot_base, refs):
            continue
        if isinstance(operation, HeapInit):
            code.extend(b"\x31\xff")  # xor edi, edi (addr = 0)
            code.extend(b"\x48\xc7\xc6" + struct.pack("<I", operation.size))
            code.extend(b"\xba\x03\x00\x00\x00")  # mov edx, 3
            code.extend(b"\x49\xc7\xc2" + struct.pack("<I", system.mmap_flags))
            code.extend(b"\x49\xc7\xc0\xff\xff\xff\xff")  # mov r8, -1
            code.extend(b"\x45\x31\xc9")  # xor r9d, r9d
            code.extend(b"\x48\xc7\xc0" + struct.pack("<I", system.mmap_number))
            code.extend(b"\x0f\x05")  # syscall
            code.extend(b"\x48\x89\x85" + struct.pack("<i", slot_base + operation.slot * 8))
        elif isinstance(operation, HeapAlloc):
            _expression(code, operation.size, slot_base, refs)
            code.extend(b"\x48\x8b\x8d" + struct.pack("<i", slot_base + operation.bump_slot * 8))
            code.extend(b"\x48\x89\x8d" + struct.pack("<i", slot_base + operation.dest_slot * 8))
            code.extend(b"\x48\x01\xc8")
            code.extend(b"\x48\x89\x85" + struct.pack("<i", slot_base + operation.bump_slot * 8))
        elif isinstance(operation, AtomicCompare):
            _expression(code, operation.value, slot_base, refs)
            code.extend(_SPILL)
            _expression(code, operation.expected, slot_base, refs)
            code.extend(_SPILL)
            _expression(code, operation.address, slot_base, refs)
            code.extend(b"\x48\x89\xc1")      # mov rcx, rax
            code.extend(b"\x48\x8b\x04\x24")  # mov rax, [rsp] (what is expected)
            code.extend(_DROP)
            code.extend(b"\x48\x8b\x14\x24")  # mov rdx, [rsp] (the value)
            code.extend(_DROP)
            code.extend(_LOCK_CMPXCHGS[operation.size])
            code.extend(
                b"\x48\x89\x85"
                + struct.pack("<i", slot_base + operation.dest_slot * 8)
            )
        elif isinstance(operation, AtomicSwap):
            _expression(code, operation.value, slot_base, refs)
            code.extend(_SPILL)
            _expression(code, operation.address, slot_base, refs)
            code.extend(b"\x48\x89\xc1")      # mov rcx, rax
            code.extend(b"\x48\x8b\x04\x24")  # mov rax, [rsp] (value)
            code.extend(_DROP)
            code.extend(_XCHGS[operation.size])
            code.extend(
                b"\x48\x89\x85"
                + struct.pack("<i", slot_base + operation.dest_slot * 8)
            )
        elif isinstance(operation, AtomicAdd):
            # The value first and the address second, so the address is in
            # rax when the spill of the value is read back.
            _expression(code, operation.value, slot_base, refs)
            code.extend(_SPILL)
            _expression(code, operation.address, slot_base, refs)
            code.extend(b"\x48\x89\xc1")      # mov rcx, rax
            code.extend(b"\x48\x8b\x04\x24")  # mov rax, [rsp]  (the value)
            code.extend(_DROP)
            code.extend(_LOCK_XADDS[operation.size])
            code.extend(
                b"\x48\x89\x85"
                + struct.pack("<i", slot_base + operation.dest_slot * 8)
            )
        elif isinstance(operation, HeapStore):
            _expression(code, operation.address, slot_base, refs)
            code.extend(_SPILL)  # 16 bytes: a call may appear in the value
            _expression(code, operation.value, slot_base, refs)
            code.extend(b"\x48\x8b\x0c\x24")  # mov rcx, [rsp] (address)
            code.extend(_DROP)
            instruction = _X86_STORES.get(operation.size)
            if instruction is None:
                raise ValueError(f"unsupported x86-64 heap store size {operation.size}")
            code.extend(instruction)
        elif isinstance(operation, FileCall):
            number, arguments = _file_call_shape(operation, system)
            # Spilled before any argument register is loaded, because
            # computing one argument may use every scratch register.
            for argument in arguments:
                _expression(code, argument, slot_base, refs)
                code.extend(_SPILL)
            # rdi, rsi, rdx, r10 - the syscall order, which is not the call
            # order: the kernel reads the fourth from r10 and not from rcx.
            loads = (
                b"\x48\x8b\x3c\x24",  # mov rdi, [rsp]
                b"\x48\x8b\x34\x24",  # mov rsi, [rsp]
                b"\x48\x8b\x14\x24",  # mov rdx, [rsp]
                b"\x4c\x8b\x14\x24",  # mov r10, [rsp]
            )
            for index in reversed(range(len(arguments))):
                code.extend(loads[index])
                code.extend(_DROP)
            code.extend(b"\x48\xc7\xc0" + struct.pack("<I", number))
            code.extend(b"\x0f\x05")
            if system.errors_use_carry:
                # jnc +3; neg rax - so every target leaves -errno behind.
                code.extend(b"\x73\x03\x48\xf7\xd8")
            # mov [rbp + slot], rax  - the kernel's answer.
            code.extend(
                b"\x48\x89\x85"
                + struct.pack("<i", slot_base + operation.dest_slot * 8)
            )
        elif isinstance(operation, WriteRuntime):
            _expression(code, operation.length, slot_base, refs)
            code.extend(_SPILL)
            _expression(code, operation.address, slot_base, refs)
            code.extend(b"\x48\x89\xc6")  # mov rsi, rax (buf)
            code.extend(b"\x48\x8b\x14\x24")  # mov rdx, [rsp] (count)
            code.extend(_DROP)
            code.extend(_mov_imm32(b"\xc7", operation.fd))  # mov rdi, fd
            code.extend(b"\x48\xc7\xc0" + struct.pack("<I", system.write_number))
            code.extend(b"\x0f\x05")
        elif isinstance(operation, Write):
            code.extend(_mov_imm32(b"\xc0", system.write_number))
            code.extend(_mov_imm32(b"\xc7", operation.fd))
            position = len(code) + 3
            code.extend(b"\x48\x8d\x35\x00\x00\x00\x00")
            code.extend(_mov_imm32(b"\xc2", len(operation.data)))
            code.extend(b"\x0f\x05")
            pending_strings.append((position, operation.data))
        elif isinstance(operation, Store):
            _expression(code, operation.value, slot_base, refs)
            code.extend(b"\x48\x89\x85" + struct.pack("<i", slot_base + operation.slot * 8))
        elif isinstance(operation, FloatStore):
            _float_expression(code, operation.value, slot_base, refs)
            code.extend(b"\xf2\x0f\x11\x85" + struct.pack("<i", slot_base + operation.slot * 8))
        elif isinstance(operation, Label):
            labels[operation.name] = len(code)
        elif isinstance(operation, Jump):
            code.extend(b"\xe9\x00\x00\x00\x00")
            branches.append((len(code) - 4, operation.target))
        elif isinstance(operation, JumpIfFalse):
            _expression(code, operation.condition, slot_base, refs)
            code.extend(b"\x48\x85\xc0\x0f\x84\x00\x00\x00\x00")
            branches.append((len(code) - 4, operation.target))
        elif isinstance(operation, Return):
            if operation.value is not None:
                _expression(code, operation.value, slot_base, refs)
            code.extend(b"\x48\x89\xec\x5d\xc3")  # mov rsp,rbp; pop rbp; ret
        elif isinstance(operation, Exit):
            code.extend(_mov_imm32(b"\xc0", system.exit_number))
            code.extend(_mov_imm32(b"\xc7", operation.status))
            code.extend(b"\x0f\x05")
        elif isinstance(operation, ExitValue):
            _expression(code, operation.value, slot_base, refs)
            code.extend(b"\x48\x89\xc7")  # mov rdi, rax
            code.extend(_mov_imm32(b"\xc0", system.exit_number))
            code.extend(b"\x0f\x05")
    _patch_branches(code, labels, branches)


def _emit_function(
    code: bytearray,
    function: Function,
    refs: "_X86Refs",
    pending_strings: list,
    system: "_Syscalls86",
) -> None:
    """Encode one callable body with a System V AMD64 frame.

    The frame is `push rbp; mov rbp, rsp; sub rsp, N`, so the saved frame
    pointer and return address sit above rbp and the function's slots below it.
    Slots are addressed at a negative displacement from rbp, which is what
    ``slot_base`` carries. N is a multiple of 16, so rsp stays 16-aligned and
    every nested call meets the ABI's alignment rule.
    """

    if function.parameters > function.stack_slots:
        raise ValueError(
            f"x86-64 function {function.name!r} has fewer stack slots than parameters"
        )
    frame = _frame_bytes(function.stack_slots, 0, f"function {function.name!r}")
    code.extend(b"\x55")  # push rbp
    code.extend(b"\x48\x89\xe5")  # mov rbp, rsp
    if frame:
        code.extend(b"\x48\x81\xec" + struct.pack("<I", frame))
    slot_base = -frame
    # Spill the incoming argument registers into slots 0..parameters-1 so the
    # body reads a parameter exactly like any other local.
    shadow = 0  # System V has no shadow space; Microsoft x64 reserves 32 bytes
    stores = (
        b"\x48\x89\xbd",  # mov [rbp+disp32], rdi
        b"\x48\x89\xb5",  # rsi
        b"\x48\x89\x95",  # rdx
        b"\x48\x89\x8d",  # rcx
        b"\x4c\x89\x85",  # r8
        b"\x4c\x89\x8d",  # r9
    )
    for index in range(min(function.parameters, len(stores))):
        code.extend(stores[index] + struct.pack("<i", slot_base + index * 8))
    # Arguments past the register count arrived in memory. [rbp] holds the
    # saved frame pointer and [rbp+8] the return address, so the caller's
    # outgoing area starts at [rbp+16].
    for index in range(len(stores), function.parameters):
        incoming = 16 + shadow + (index - len(stores)) * 8
        code.extend(b"\x48\x8b\x85" + struct.pack("<i", incoming))  # mov rax,[rbp+in]
        code.extend(b"\x48\x89\x85" + struct.pack("<i", slot_base + index * 8))
    _emit_x86_operations(
        code, function.operations, slot_base, refs, pending_strings, system
    )
    # Fall off the end: return an unspecified value, as the IR allows.
    code.extend(b"\x48\x89\xec")  # mov rsp, rbp
    code.extend(b"\x5d")  # pop rbp
    code.extend(b"\xc3")  # ret


def encode_darwin_extern(
    module: Module, code_address: int, image_statics: bool = True
) -> tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]:
    """Encode a darwin x86-64 module that may call dyld-bound symbols.

    The arm64 sibling's contract, unchanged: the `.text`, the ordered GOT
    reference sites so the Mach-O writer can lay out `__got` and the bind
    opcodes, and the static-address sites for it to point at `__DATA`.

    Static storage goes in the image rather than in a mapping reached through
    r15, for the reason the arm64 encoder gives about x28. An image that binds
    CPython can hand it a function to call - that is what a compiled closure is
    - and a callback entered from inside CPython's own frames finds CPython's
    value in that callee-saved register, not this program's.
    """

    # LC_MAIN: dyld calls this image rather than jumping to it.
    code, refs = _encode_x86(
        module, "darwin", code_address, image_statics, entered_by_call=True
    )
    return code, refs.externs, refs.statics


def encode_linux_extern(
    module: Module, code_address: int
) -> tuple[bytes, list[tuple[int, str]], list[tuple[int, int]]]:
    """A linux x86-64 module that may call symbols the loader binds.

    The same encoder as everything else here, keeping what it already works
    out rather than discarding it: the call sites so the ELF writer can lay
    out a GOT, and the static sites so it can point them at the writable
    segment rather than a register a callback would find someone else's value
    in.
    """
    code, refs = _encode_x86(module, "linux", code_address, image_statics=True)
    return code, refs.externs, refs.statics


def encode(module: Module, platform: str, code_address: int) -> bytes:
    """Encode native syscalls directly; no text assembly is produced."""

    return _encode_x86(module, platform, code_address, image_statics=False)[0]


def _encode_x86(
    module: Module,
    platform: str,
    code_address: int,
    image_statics: bool = False,
    entered_by_call: bool = False,
) -> tuple[bytes, "_X86Refs"]:
    # Named rather than positional: this record has grown, and a tuple
    # unpacked in order put `errors_use_carry` in the middle of the file
    # numbers the moment a field was added between them. Nothing about that
    # failure would have been visible except a syscall that did the wrong
    # thing on one platform.
    if platform == "linux":
        system = _Syscalls86(
            write_number=1,
            exit_number=231,  # exit_group: its threads end with a program
            mmap_number=9,
            mmap_flags=0x22,  # MAP_PRIVATE | MAP_ANONYMOUS
            open_number=2,
            read_number=0,
            close_number=3,
            # This kernel is old enough to have the plain path syscalls.
            lseek_number=8,
            mkdir_number=83,
            rmdir_number=84,
            unlink_number=87,
            rename_number=82,
            access_number=21,
        )
    elif platform == "darwin":
        system = _Syscalls86(
            write_number=0x02000004,
            exit_number=0x02000001,
            mmap_number=0x020000C5,
            mmap_flags=0x1002,  # MAP_ANON | MAP_PRIVATE
            open_number=0x02000005,
            read_number=0x02000003,
            close_number=0x02000006,
            # The BSD numbers macOS keeps, each in syscall class 2.
            lseek_number=0x020000C7,   # 199
            mkdir_number=0x02000088,   # 136
            rmdir_number=0x02000089,   # 137
            unlink_number=0x0200000A,  # 10
            rename_number=0x02000080,  # 128
            access_number=0x02000021,  # 33
            errors_use_carry=True,
        )
    else:
        raise ValueError(f"unsupported x86-64 syscall platform: {platform}")

    code = bytearray()
    # System V wants rsp 16-byte aligned *at the call instruction*, so that the
    # callee sees rsp+8 aligned once its return address is pushed. Where the
    # program starts from decides what has to be subtracted to get there.
    #
    # An image the kernel starts - a static Mach-O with LC_UNIXTHREAD, or an
    # ELF at its entry point - begins with rsp already 16-byte aligned, so a
    # frame that is a multiple of 16 keeps it so. An image entered through
    # LC_MAIN does not: dyld *calls* it the way it calls any C function, and
    # its return address is already on the stack, leaving rsp 8 past alignment.
    # A multiple-of-16 frame preserves that 8 and every call made from here
    # hands the callee a stack misaligned by exactly that.
    #
    # Which is a fault, not a slowdown: the first aligned SSE store in the
    # callee - `movaps` to a stack slot, which CPython's own start-up does -
    # raises a general-protection fault. Rosetta does not enforce the
    # alignment, so this ran perfectly on Apple silicon and segfaulted inside
    # `_PyRuntimeState_Init` on a real Intel Mac.
    entry_frame = _frame_bytes(module.stack_slots) + (8 if entered_by_call else 0)
    code.extend(_sub_stack(entry_frame))
    code.extend(b"\x48\x89\xe5")  # mov rbp, rsp; stable variable base
    operations = list(module.operations)
    if operations and isinstance(operations[0], EntryArguments):
        capture = operations[0]
        operations = operations[1:]
        # Before the static mapping below, whose mmap answers in rax and takes
        # rdi and rsi as arguments - which is where the count and the vector
        # are on the kernel that passes them in registers.
        if platform == "darwin":
            # Measured: macOS hands them to the entry point the way it hands
            # arguments to a C main.
            code.extend(b"\x48\x89\xbd" + struct.pack("<i", capture.count_slot * 8))
            code.extend(b"\x48\x89\xb5" + struct.pack("<i", capture.vector_slot * 8))
        else:
            # Linux leaves them on the stack: the count where the stack
            # pointer was at entry, the vector directly above it. The prologue
            # has already moved it down by one frame.
            code.extend(b"\x48\x8d\x85" + struct.pack("<i", entry_frame))  # lea rax,[rbp+f]
            code.extend(b"\x48\x8b\x08")  # mov rcx, [rax]
            code.extend(b"\x48\x89\x8d" + struct.pack("<i", capture.count_slot * 8))
            code.extend(b"\x48\x83\xc0\x08")  # add rax, 8
            code.extend(b"\x48\x89\x85" + struct.pack("<i", capture.vector_slot * 8))
    if module.static_bytes and not image_statics:
        # One anonymous read/write mapping for every file-scope object, with
        # its base parked in r15 for the whole run. r15 is callee-saved and
        # this backend never writes it elsewhere, so a global keeps its address
        # across calls.
        code.extend(b"\x31\xff")  # xor edi, edi
        code.extend(b"\x48\xc7\xc6" + struct.pack("<I", module.static_bytes))
        code.extend(b"\xba\x03\x00\x00\x00")  # mov edx, PROT_READ|PROT_WRITE
        code.extend(b"\x49\xc7\xc2" + struct.pack("<I", system.mmap_flags))
        code.extend(b"\x49\xc7\xc0\xff\xff\xff\xff")  # mov r8, -1
        code.extend(b"\x45\x31\xc9")  # xor r9d, r9d
        code.extend(b"\x48\xc7\xc0" + struct.pack("<I", system.mmap_number))
        code.extend(b"\x0f\x05")  # syscall
        code.extend(b"\x49\x89\xc7")  # mov r15, rax

    refs = _X86Refs(image_statics=image_statics)
    module = dataclasses.replace(module, operations=operations)
    pending_strings: list[tuple[int, bytes]] = []
    _emit_x86_operations(
        code, module.operations, 0, refs, pending_strings, system
    )

    offsets: dict[str, int] = {}
    for function in module.functions:
        if function.name in offsets:
            raise ValueError(f"duplicate native IR function {function.name!r}")
        offsets[function.name] = len(code)
        _emit_function(code, function, refs, pending_strings, system)

    # call rel32 and lea rip-relative are both relative to the END of the
    # instruction, which is the four displacement bytes plus nothing more.
    for position, name in refs.calls:
        if name not in offsets:
            raise ValueError(f"call to undefined native IR function {name!r}")
        struct.pack_into("<i", code, position, offsets[name] - (position + 4))
    for position, name in refs.addresses:
        if name not in offsets:
            raise ValueError(
                f"address taken of undefined native IR function {name!r}"
            )
        struct.pack_into("<i", code, position, offsets[name] - (position + 4))

    for displacement_position, data in (*pending_strings, *refs.strings):
        data_offset = len(code)
        displacement = data_offset - (displacement_position + 4)
        struct.pack_into("<i", code, displacement_position, displacement)
        code += data
    return bytes(code), refs


def encode_windows(
    module: Module,
    code_address: int,
    imports: dict[str, int],
    statics_address: int | None = None,
) -> bytes:
    """Encode calls through a Windows x64 import-address table.

    `statics_address` puts file-scope storage in the image, at that address,
    instead of in the VirtualAlloc block whose base lives in r15. An image that
    binds CPython needs it for the reason the darwin encoders give: r15 is
    callee-saved, so while CPython's frame is live r15 is CPython's, and a
    compiled function called back from the interpreter would read a static out
    of whatever the interpreter left there.
    """

    variable_base = 0x38
    code = bytearray(_sub_stack(_frame_bytes(module.stack_slots, variable_base)))
    code.extend(b"\x48\x89\xe5")  # mov rbp, rsp
    address_patches: list[tuple[int, int]] = []
    string_patches: list[tuple[int, bytes]] = []
    labels: dict[str, int] = {}
    branches: list[tuple[int, str]] = []

    def indirect_call(symbol: str) -> None:
        instruction = len(code)
        code.extend(b"\xff\x15\x00\x00\x00\x00")
        address_patches.append((instruction + 2, imports[symbol]))

    refs = _X86Refs(
        registers=4, shadow=32, image_statics=statics_address is not None
    )
    # An extern call and a static both become a rip-relative reference the tail
    # of this function patches from an absolute address, so both are handed to
    # `address_patches` rather than to the darwin site lists.
    # An extern call goes straight through the import table, and a static
    # resolves against the image's own block; both are absolute addresses the
    # tail of this function turns into rip-relative displacements.
    refs.extern_call = indirect_call
    refs.statics = _WindowsStatics(address_patches, statics_address or 0)

    if module.static_bytes and statics_address is None:
        # VirtualAlloc(NULL, size, MEM_COMMIT|MEM_RESERVE, PAGE_READWRITE)
        # The result is a zero-filled writable block; its base stays in
        # r15, which is callee-saved and untouched elsewhere here.
        code.extend(b"\x48\x31\xc9")  # xor rcx, rcx (lpAddress = NULL)
        code.extend(b"\x48\xc7\xc2" + struct.pack("<I", module.static_bytes))
        code.extend(b"\x41\xb8\x00\x30\x00\x00")  # mov r8d, 0x3000
        code.extend(b"\x41\xb9\x04\x00\x00\x00")  # mov r9d, PAGE_READWRITE
        code.extend(b"\x48\x83\xec\x20")  # shadow space
        indirect_call("VirtualAlloc")
        code.extend(b"\x48\x83\xc4\x20")
        code.extend(b"\x49\x89\xc7")  # mov r15, rax

    def emit(operations, slot_base: int, _epilogue=b"") -> None:
        """Encode one body. Labels are body-local; imports are shared."""

        nonlocal labels, branches
        labels = {}
        branches = []
        for operation in operations:
            if _stack_operation(code, operation, slot_base, refs):
                continue
            if isinstance(operation, Return):
                if operation.value is not None:
                    _expression(code, operation.value, slot_base, refs)
                code.extend(_epilogue)
                continue
            if isinstance(operation, HeapInit):
                # VirtualAlloc(NULL, size, MEM_COMMIT|MEM_RESERVE, PAGE_READWRITE)
                # is Windows' equivalent of the anonymous mmap POSIX uses for
                # the arena: one reservation, zero-filled, never grown.
                code.extend(b"\x48\x31\xc9")  # xor rcx, rcx (lpAddress = NULL)
                code.extend(b"\x48\xc7\xc2" + struct.pack("<I", operation.size))
                code.extend(b"\x41\xb8\x00\x30\x00\x00")  # mov r8d, MEM_COMMIT|MEM_RESERVE
                code.extend(b"\x41\xb9\x04\x00\x00\x00")  # mov r9d, PAGE_READWRITE
                code.extend(_SHADOW)
                indirect_call("VirtualAlloc")
                code.extend(_UNSHADOW)
                code.extend(
                    b"\x48\x89\x85"
                    + struct.pack("<i", slot_base + operation.slot * 8)
                )
                # A failed reservation returns NULL. Every later heap access
                # would then write through 0, so stop instead of running on.
                code.extend(b"\x48\x85\xc0")  # test rax, rax
                jump_at = len(code)
                code.extend(b"\x75\x00")  # jnz over the failure path
                code.extend(b"\xb9\x03\x00\x00\x00")  # mov ecx, 3
                code.extend(_SHADOW)
                indirect_call("ExitProcess")
                code[jump_at + 1] = len(code) - (jump_at + 2)
                continue
            if isinstance(operation, HeapAlloc):
                # Pure slot arithmetic, identical to the POSIX encoder: the
                # bump pointer moves and the old value is the allocation.
                _expression(code, operation.size, slot_base, refs)
                code.extend(
                    b"\x48\x8b\x8d"
                    + struct.pack("<i", slot_base + operation.bump_slot * 8)
                )
                code.extend(
                    b"\x48\x89\x8d"
                    + struct.pack("<i", slot_base + operation.dest_slot * 8)
                )
                code.extend(b"\x48\x01\xc8")  # add rax, rcx
                code.extend(
                    b"\x48\x89\x85"
                    + struct.pack("<i", slot_base + operation.bump_slot * 8)
                )
                continue
            if isinstance(operation, WriteRuntime):
                # Same WriteFile sequence the constant Write below uses; only
                # the buffer and count come from expressions rather than from
                # the image. They are spilled because GetStdHandle returns in
                # rax and takes the shadow space at [rsp].
                _expression(code, operation.length, slot_base, refs)
                code.extend(_SPILL)
                _expression(code, operation.address, slot_base, refs)
                code.extend(_SPILL)
                # -11 is STD_OUTPUT_HANDLE and -12 is STD_ERROR_HANDLE.
                code.extend(
                    b"\xb9" + struct.pack("<i", -11 if operation.fd == 1 else -12)
                )
                code.extend(b"\x48\x83\xec\x20")  # shadow, below the spills
                indirect_call("GetStdHandle")
                code.extend(b"\x48\x83\xc4\x20")
                code.extend(b"\x48\x89\xc1")  # mov rcx, rax (hFile)
                code.extend(b"\x48\x8b\x14\x24")  # mov rdx, [rsp] (buffer)
                code.extend(_DROP)
                code.extend(b"\x4c\x8b\x04\x24")  # mov r8, [rsp] (count)
                code.extend(_DROP)
                code.extend(b"\x48\x83\xec\x30")  # sub rsp, 48
                code.extend(b"\x4c\x8d\x4c\x24\x28")  # lea r9, [rsp+0x28]
                code.extend(b"\x48\xc7\x44\x24\x20\x00\x00\x00\x00")
                indirect_call("WriteFile")
                code.extend(b"\x48\x83\xc4\x30")  # add rsp, 48
                continue
            if isinstance(operation, AtomicCompare):
                _expression(code, operation.value, slot_base, refs)
                code.extend(_SPILL)
                _expression(code, operation.expected, slot_base, refs)
                code.extend(_SPILL)
                _expression(code, operation.address, slot_base, refs)
                code.extend(b"\x48\x89\xc1")      # mov rcx, rax
                code.extend(b"\x48\x8b\x04\x24")  # mov rax, [rsp] (what is expected)
                code.extend(_DROP)
                code.extend(b"\x48\x8b\x14\x24")  # mov rdx, [rsp] (the value)
                code.extend(_DROP)
                code.extend(_LOCK_CMPXCHGS[operation.size])
                code.extend(
                    b"\x48\x89\x85"
                    + struct.pack("<i", slot_base + operation.dest_slot * 8)
                )
                continue
            if isinstance(operation, AtomicSwap):
                _expression(code, operation.value, slot_base, refs)
                code.extend(_SPILL)
                _expression(code, operation.address, slot_base, refs)
                code.extend(b"\x48\x89\xc1")      # mov rcx, rax
                code.extend(b"\x48\x8b\x04\x24")  # mov rax, [rsp] (value)
                code.extend(_DROP)
                code.extend(_XCHGS[operation.size])
                code.extend(
                    b"\x48\x89\x85"
                    + struct.pack("<i", slot_base + operation.dest_slot * 8)
                )
                continue
            if isinstance(operation, AtomicAdd):
                # The value first and the address second, so the address is
                # in rax when the spill of the value is read back.
                _expression(code, operation.value, slot_base, refs)
                code.extend(_SPILL)
                _expression(code, operation.address, slot_base, refs)
                code.extend(b"\x48\x89\xc1")      # mov rcx, rax
                code.extend(b"\x48\x8b\x04\x24")  # mov rax, [rsp] (value)
                code.extend(_DROP)
                code.extend(_LOCK_XADDS[operation.size])
                code.extend(
                    b"\x48\x89\x85"
                    + struct.pack("<i", slot_base + operation.dest_slot * 8)
                )
                continue
            if isinstance(operation, HeapStore):
                # Plain memory, not the arena: a C store through a pointer needs no
                # mmap, so it works on Windows exactly as it does on POSIX.
                _expression(code, operation.address, slot_base, refs)
                code.extend(b"\x50")  # push rax
                _expression(code, operation.value, slot_base, refs)
                code.extend(b"\x59")  # pop rcx (rcx = address)
                instruction = _X86_STORES.get(operation.size)
                if instruction is None:
                    raise ValueError(f"unsupported x86-64 heap store size {operation.size}")
                code.extend(instruction)
                continue
            if isinstance(operation, Write):
                # STD_OUTPUT_HANDLE (-11) for fd 1, STD_ERROR_HANDLE (-12) for fd 2.
                handle = -11 if operation.fd == 1 else -12
                # 48 bytes, not 32: WriteFile takes five arguments, so above
                # the shadow area there is the fifth at [rsp+0x20] and the
                # count it writes back at [rsp+0x28]. Rounded to a multiple
                # of sixteen, because the ABI wants rsp aligned at the call.
                code.extend(b"\xb9" + struct.pack("<i", handle))
                code.extend(_SHADOW)
                indirect_call("GetStdHandle")
                code.extend(_UNSHADOW)
                code.extend(b"\x48\x89\xc1")
                displacement_position = len(code) + 3
                code.extend(b"\x48\x8d\x15\x00\x00\x00\x00")
                string_patches.append((displacement_position, operation.data))
                code.extend(b"\x41\xb8" + struct.pack("<I", len(operation.data)))
                code.extend(b"\x48\x83\xec\x30")  # sub rsp, 48
                code.extend(b"\x4c\x8d\x4c\x24\x28")
                code.extend(b"\x48\xc7\x44\x24\x20\x00\x00\x00\x00")
                indirect_call("WriteFile")
                code.extend(b"\x48\x83\xc4\x30")  # add rsp, 48
            elif isinstance(operation, Store):
                _expression(code, operation.value, slot_base, refs)
                code.extend(
                    b"\x48\x89\x85"
                    + struct.pack("<i", slot_base + operation.slot * 8)
                )
            elif isinstance(operation, FloatStore):
                _float_expression(code, operation.value, slot_base, refs)
                code.extend(
                    b"\xf2\x0f\x11\x85"
                    + struct.pack("<i", slot_base + operation.slot * 8)
                )  # movsd [rbp+disp], xmm0
            elif isinstance(operation, Label):
                labels[operation.name] = len(code)
            elif isinstance(operation, Jump):
                code.extend(b"\xe9\x00\x00\x00\x00")
                branches.append((len(code) - 4, operation.target))
            elif isinstance(operation, JumpIfFalse):
                _expression(code, operation.condition, slot_base, refs)
                code.extend(b"\x48\x85\xc0\x0f\x84\x00\x00\x00\x00")
                branches.append((len(code) - 4, operation.target))
            elif isinstance(operation, Exit):
                code.extend(b"\xb9" + struct.pack("<I", operation.status))
                code.extend(_SHADOW)
                indirect_call("ExitProcess")
            elif isinstance(operation, ExitValue):
                _expression(code, operation.value, slot_base, refs)
                code.extend(b"\x89\xc1")  # mov ecx, eax
                code.extend(_SHADOW)
                indirect_call("ExitProcess")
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
                    f"{name} is not supported on Windows x86-64"
                )

        _patch_branches(code, labels, branches)

    emit(module.operations, variable_base)

    # Microsoft x64: arguments in rcx, rdx, r8, r9; the caller also owns 32
    # bytes of shadow space, which each body reserves as part of its frame.
    offsets: dict[str, int] = {}
    for function in module.functions:
        if function.name in offsets:
            raise ValueError(f"duplicate native IR function {function.name!r}")
        offsets[function.name] = len(code)
        frame = _frame_bytes(function.stack_slots, 0, f"function {function.name!r}")
        code.extend(b"\x55\x48\x89\xe5")  # push rbp; mov rbp, rsp
        if frame:
            code.extend(b"\x48\x81\xec" + struct.pack("<I", frame))
        stores = (
            b"\x48\x89\x8d",  # mov [rbp+disp32], rcx
            b"\x48\x89\x95",  # rdx
            b"\x4c\x89\x85",  # r8
            b"\x4c\x89\x8d",  # r9
        )
        for index in range(min(function.parameters, len(stores))):
            code.extend(stores[index] + struct.pack("<i", -frame + index * 8))
        # Past the fourth, arguments arrive in memory above the caller's 32
        # bytes of shadow space: [rbp] is the saved frame pointer, [rbp+8] the
        # return address, [rbp+16..47] the shadow area.
        for index in range(len(stores), function.parameters):
            incoming = 16 + 32 + (index - len(stores)) * 8
            code.extend(b"\x48\x8b\x85" + struct.pack("<i", incoming))
            code.extend(b"\x48\x89\x85" + struct.pack("<i", -frame + index * 8))
        epilogue = b"\x48\x89\xec\x5d\xc3"  # mov rsp,rbp; pop rbp; ret
        emit(function.operations, -frame, epilogue)
        code.extend(epilogue)
    for position, name in refs.calls:
        if name not in offsets:
            raise ValueError(f"call to undefined native IR function {name!r}")
        struct.pack_into("<i", code, position, offsets[name] - (position + 4))
    for position, name in refs.addresses:
        if name not in offsets:
            raise ValueError(f"address taken of undefined function {name!r}")
        struct.pack_into("<i", code, position, offsets[name] - (position + 4))
    for position, target_address in address_patches:
        next_address = code_address + position + 4
        struct.pack_into("<i", code, position, target_address - next_address)
    # The operation-level strings and the ones used as a value share the
    # mechanism: the bytes go after the code and the displacement reaches them.
    for position, data in (*string_patches, *refs.strings):
        data_address = code_address + len(code)
        next_address = code_address + position + 4
        struct.pack_into("<i", code, position, data_address - next_address)
        code.extend(data)
    return bytes(code)
