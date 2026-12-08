"""A call to a function that is one expression becomes that expression.

A C++ program is made of functions that do almost nothing: `size()` reads a
field, `operator[]` adds an offset, `std::less` compares two words, the
function a map calls to find a node's key adds eight to a pointer. Each was a
call - arguments moved to registers, a frame built and taken down, registers
saved and restored - around one or two instructions of work, and a loop over
a container spent most of its time arriving and leaving.

So a function whose whole body is `return expression;` is written into its
caller, where every one of these holds:

* the expression calls nothing, and reads its parameters and nothing else of
  its own frame;
* every argument at the call calls nothing either. With no call anywhere,
  nothing is written between the first thing worked out and the last, so the
  order the pieces are worked out in cannot be seen and none of it has to be
  kept;
* an argument read more than once is small enough to be written more than
  once, there being no place to keep it;
* the result is no larger than a limit, so a body does not grow without end.

Anything else stays a call. The function itself stays too: its address may
have been taken, and nothing here looks for who else still calls it.

The pass is on the IR, so it is the same for every machine a program is
built for.
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass, replace

from .ir import (
    BitsFloat,
    Call,
    CStringConstant,
    FloatBinary,
    FloatBits,
    FloatCompare,
    FloatConstant,
    FloatToInt,
    FloatUnary,
    Function,
    FunctionAddress,
    GlobalAddress,
    HeapLoad,
    IntBinary,
    IntCompare,
    IntConstant,
    IntToFloat,
    IntUnary,
    Return,
    SlotAddress,
)

#: What an expression may be made of and still be worked out in any order,
#: any number of times, with the same answer: it reads, and writes nothing.
_QUIET = (
    IntConstant,
    GlobalAddress,
    FunctionAddress,
    CStringConstant,
    IntUnary,
    IntBinary,
    IntCompare,
    FloatConstant,
    FloatUnary,
    FloatBinary,
    FloatCompare,
    IntToFloat,
    FloatToInt,
    BitsFloat,
    FloatBits,
    HeapLoad,
    SlotAddress,
)

#: The most nodes a body may have and be written into its callers.
_LARGEST_BODY = 48

#: The most nodes an argument may have and be written out more than once.
_LARGEST_REPEATED = 3

#: The most nodes one call may become, arguments and all.
_LARGEST_RESULT = 160

#: How many times the functions are gone over. A function calling only what
#: was written into it on one round is itself one expression on the next.
_ROUNDS = 4

_FIELDS: "dict[type, tuple[str, ...]]" = {}


def _fields_of(kind: type) -> "tuple[str, ...]":
    names = _FIELDS.get(kind)
    if names is None:
        names = tuple(one.name for one in fields(kind))
        _FIELDS[kind] = names
    return names


def _is_a_node(value: object) -> bool:
    return is_dataclass(value) and not isinstance(value, type)


def _rebuilt(node, change):
    """`node` with `change` applied to every node inside it, innermost first.

    The same object comes back when nothing in it changed, so a body no call
    in which was replaced is not copied.
    """

    different = None
    for name in _fields_of(type(node)):
        value = getattr(node, name)
        if _is_a_node(value):
            fresh = _rebuilt(value, change)
        elif isinstance(value, tuple) and value and _is_a_node(value[0]):
            made = tuple(
                _rebuilt(one, change) if _is_a_node(one) else one for one in value
            )
            fresh = (
                value
                if all(new is old for new, old in zip(made, value))
                else made
            )
        else:
            continue
        if fresh is not value:
            if different is None:
                different = {}
            different[name] = fresh
    if different:
        node = replace(node, **different)
    return change(node)


def _size(node) -> int:
    """How many nodes `node` is, itself included."""

    total = 1
    for name in _fields_of(type(node)):
        value = getattr(node, name)
        if _is_a_node(value):
            total += _size(value)
        elif isinstance(value, tuple):
            total += sum(_size(one) for one in value if _is_a_node(one))
    return total


def _is_quiet(node, parameters: "int | None" = None) -> bool:
    """Whether `node` reads and writes nothing, and calls nothing.

    With `parameters` given it is a body being asked about, and a slot of its
    frame may be named in one way only: as the whole address of a load, and
    then only a slot a parameter arrived in. A slot's address used for
    anything else - handed on, added to - is memory the caller does not have.
    """

    if isinstance(node, HeapLoad) and isinstance(node.address, SlotAddress):
        if parameters is None:
            return True
        return 0 <= node.address.slot < parameters and node.size in (1, 2, 4, 8)
    if not isinstance(node, _QUIET):
        return False
    if isinstance(node, SlotAddress) and parameters is not None:
        return False
    for name in _fields_of(type(node)):
        value = getattr(node, name)
        if _is_a_node(value):
            if not _is_quiet(value, parameters):
                return False
        elif isinstance(value, tuple):
            for one in value:
                if _is_a_node(one) and not _is_quiet(one, parameters):
                    return False
    return True


def _reads_of(node, counts: "dict[int, int]") -> None:
    """Count, per parameter slot, how many times `node` reads it."""

    if isinstance(node, HeapLoad) and isinstance(node.address, SlotAddress):
        counts[node.address.slot] = counts.get(node.address.slot, 0) + 1
        return
    for name in _fields_of(type(node)):
        value = getattr(node, name)
        if _is_a_node(value):
            _reads_of(value, counts)
        elif isinstance(value, tuple):
            for one in value:
                if _is_a_node(one):
                    _reads_of(one, counts)


def _one_expression(function: Function):
    """The expression `function` is, or None when it is more than one.

    The C front end closes every body with a `return 0` nothing reaches, so a
    body of one statement is two returns; anything after the first is never
    run and does not count.
    """

    if not function.register_homes or not function.operations:
        return None
    first = function.operations[0]
    if not isinstance(first, Return) or first.value is None:
        return None
    if not all(isinstance(later, Return) for later in function.operations[1:]):
        return None
    body = first.value
    if _size(body) > _LARGEST_BODY or not _is_quiet(body, function.parameters):
        return None
    return body


def _read_as(argument, size: int, signed: bool):
    """What a load of `size` bytes reads from the slot `argument` was put in.

    The slot holds the whole word; a narrower read takes its low bytes and
    widens them, which is a shift up and a shift back down, or a mask.
    """

    if size == 8:
        return argument
    bits = size * 8
    if signed:
        up = IntConstant(64 - bits)
        return IntBinary("rshift", IntBinary("lshift", argument, up), up)
    return IntBinary("and", argument, IntConstant((1 << bits) - 1))


def inline_leaves(
    functions: "list[Function]", entry: list
) -> "tuple[list[Function], list, int]":
    """Write every one-expression function into its callers.

    Returns the functions, the entry point's operations, and how many calls
    were replaced.
    """

    replaced = 0
    for _round in range(_ROUNDS):
        bodies = {}
        for function in functions:
            body = _one_expression(function)
            if body is not None:
                counts: "dict[int, int]" = {}
                _reads_of(body, counts)
                bodies[function.name] = (function.parameters, body, counts)
        if not bodies:
            break
        made = [0]

        def change(node):
            if not isinstance(node, Call):
                return node
            known = bodies.get(node.name)
            if known is None:
                return node
            parameters, body, counts = known
            if len(node.arguments) != parameters:
                return node
            total = _size(body)
            for index, argument in enumerate(node.arguments):
                if not _is_quiet(argument):
                    return node
                read = counts.get(index, 0)
                size = _size(argument)
                if read > 1 and size > _LARGEST_REPEATED:
                    return node
                total += read * size
            if total > _LARGEST_RESULT:
                return node
            arguments = node.arguments

            def filled(inner):
                if isinstance(inner, HeapLoad) and isinstance(
                    inner.address, SlotAddress
                ):
                    return _read_as(
                        arguments[inner.address.slot], inner.size, inner.signed
                    )
                return inner

            made[0] += 1
            return _filled(body, filled)

        fresh_functions = []
        for function in functions:
            operations = [_rebuilt(one, change) for one in function.operations]
            if any(new is not old for new, old in zip(operations, function.operations)):
                function = replace(function, operations=operations)
            fresh_functions.append(function)
        functions = fresh_functions
        entry = [_rebuilt(one, change) for one in entry]
        if not made[0]:
            break
        replaced += made[0]
    return functions, entry, replaced


def _filled(body, fill):
    """`body` with each read of a parameter replaced by what `fill` answers.

    Top down, unlike `_rebuilt`: what replaces a read is the caller's own
    expression, whose loads of the caller's slots are not parameters of
    anything and must not be looked at again.
    """

    if isinstance(body, HeapLoad) and isinstance(body.address, SlotAddress):
        return fill(body)
    different = None
    for name in _fields_of(type(body)):
        value = getattr(body, name)
        if _is_a_node(value):
            fresh = _filled(value, fill)
        elif isinstance(value, tuple) and value and _is_a_node(value[0]):
            fresh = tuple(
                _filled(one, fill) if _is_a_node(one) else one for one in value
            )
            if all(new is old for new, old in zip(fresh, value)):
                fresh = value
        else:
            continue
        if fresh is not value:
            if different is None:
                different = {}
            different[name] = fresh
    return replace(body, **different) if different else body
