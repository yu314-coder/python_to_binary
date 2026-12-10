"""A function of integers and nothing else, written a second time as C's own.

The C-API tier holds an integer in a register inside one function, and gives
it back to the heap at every call: the argument is made into an object, the
callee takes it apart again, and its answer comes back as another object. A
function that calls itself - the plain recursive `fib` - spent all of its
time making and releasing those objects, and ran at the interpreter's speed.

Some functions need none of it. One whose parameters are only ever used as
integers, whose body is assignments, `if`, `while` and `return` over integer
arithmetic, and which calls nothing but functions of the same kind, can be
written as a C function taking and answering machine words. This module finds
those functions and writes that second version of each - its *twin*.

A twin is entered from the ordinary function, when every argument it was
handed is exactly an `int` that fits a word. It can decline at any point: an
addition that overflows, a division by zero, a path that falls off the end
and so answers `None`, more depth than the interpreter allows. Declining is
always safe because a twin does nothing that can be seen - it writes no
global, calls nothing of the program's but other twins, raises nothing - so
the ordinary function simply runs from the top as if the twin had never been
tried, and whatever Python does in that case, it does: the big integer, the
`ZeroDivisionError`, the `RecursionError`.

What is not written as a twin is everything else, and it is decided by what
the function *is*, read off its syntax tree - not by its name.
"""

from __future__ import annotations

import ast

from .capi_floats import is_machine_float
from .capi_ints import is_machine_integer

#: The operators a twin works out, and how each is spelled here.
_ARITHMETIC = {
    ast.Add: "add",
    ast.Sub: "sub",
    ast.Mult: "mul",
    ast.FloorDiv: "div",
    ast.Mod: "mod",
    ast.BitAnd: "&",
    ast.BitOr: "|",
    ast.BitXor: "^",
    ast.Div: "true",
}

#: The operators that are an integer's alone: a float under one of them is
#: either an error or an answer with rules of its own, and is not written.
_INTEGER_ONLY = (ast.FloorDiv, ast.Mod, ast.BitAnd, ast.BitOr, ast.BitXor)

#: The largest integer every double can hold exactly. Past it, turning an
#: integer into a float rounds, and Python compares and divides integers as
#: the numbers they are, without rounding first.
_EXACT = 9007199254740992

_COMPARISONS = {
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.Eq: "==",
    ast.NotEq: "!=",
}

#: How many times a function's twin may decline before it is no longer tried.
#: A function that overflows every time it is called would otherwise do its
#: work twice for ever.
_PATIENCE = 8

#: The state one entry into twins carries down every call it makes: whether
#: one of them declined, and how many levels of calls the interpreter has been
#: told about; how deep a call is, it is handed. On the stack of the function that
#: entered, so two threads each have their own.
PRELUDE = r"""
struct _py2bin_twin { int declined; long long told; };
"""


class _NotATwin(Exception):
    """The function does something a twin cannot."""


def _parameters(node: ast.FunctionDef) -> "list[str] | None":
    arguments = node.args
    if arguments.vararg or arguments.kwarg or arguments.kwonlyargs:
        return None
    return [one.arg for one in (*arguments.posonlyargs, *arguments.args)]


class _Reader:
    """Reads one function and says whether a twin of it can be written.

    It checks two things at once: that every construct is one of the few a
    twin has, and that no name is read on a path where it might not have
    been given a value - which in Python is an error with a message, and in
    C would be whatever the register held.
    """

    def __init__(self, node: ast.FunctionDef, candidates: "set[str]") -> None:
        self.node = node
        self.candidates = candidates
        self.parameters = _parameters(node) or []
        self.locals: "set[str]" = set()
        self.calls: "set[str]" = set()
        for inner in ast.walk(node):
            if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Store):
                self.locals.add(inner.id)
        self.locals -= set(self.parameters)
        self.mine = self.locals | set(self.parameters)

    def read(self) -> None:
        body = list(self.node.body)
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            body = body[1:]
        self.statements(body, set(self.parameters))

    # ``given`` is the set of names certainly holding a value; None means
    # the point cannot be reached, where every name counts as given.
    def statements(self, body: "list[ast.stmt]", given: "set[str] | None"):
        for statement in body:
            if given is None:
                # After a `return`, `break` or `continue`. It is never run,
                # but it is still read: what it holds has to be writable.
                self.statement(statement, set(self.mine))
                continue
            given = self.statement(statement, given)
        return given

    def statement(self, node: ast.stmt, given: "set[str]"):
        if isinstance(node, ast.Pass):
            return given
        if isinstance(node, ast.Return):
            if node.value is None:
                raise _NotATwin
            self.value(node.value, given)
            return None
        if isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                raise _NotATwin
            self.value(node.value, given)
            return given | {node.targets[0].id}
        if isinstance(node, ast.AugAssign):
            if not isinstance(node.target, ast.Name) or type(node.op) not in _ARITHMETIC:
                raise _NotATwin
            self.name(node.target.id, given)
            self.value(node.value, given)
            return given
        if isinstance(node, ast.If):
            self.test(node.test, given)
            first = self.statements(node.body, set(given))
            second = self.statements(node.orelse, set(given))
            if first is None:
                return second
            if second is None:
                return first
            return first & second
        if isinstance(node, ast.While):
            if node.orelse:
                raise _NotATwin
            self.test(node.test, given)
            self.statements(node.body, set(given))
            # Whatever the body gave may not have been given: it may not
            # have run. `while 1:` with no way out is not treated as one.
            return given
        if isinstance(node, (ast.Break, ast.Continue)):
            return None
        raise _NotATwin

    def name(self, name: str, given: "set[str]") -> None:
        if name not in self.mine or name not in given:
            raise _NotATwin

    def value(self, node: ast.expr, given: "set[str]") -> None:
        if isinstance(node, ast.Constant):
            if not is_machine_integer(node) and not is_machine_float(node):
                raise _NotATwin
            return
        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                raise _NotATwin
            self.name(node.id, given)
            return
        if isinstance(node, ast.BinOp):
            if type(node.op) not in _ARITHMETIC:
                raise _NotATwin
            self.value(node.left, given)
            self.value(node.right, given)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            self.value(node.operand, given)
            return
        if isinstance(node, ast.IfExp):
            self.test(node.test, given)
            self.value(node.body, given)
            self.value(node.orelse, given)
            return
        if isinstance(node, ast.Call):
            if (
                not isinstance(node.func, ast.Name)
                or node.keywords
                or node.func.id in self.mine
                or node.func.id not in self.candidates
                or any(isinstance(one, ast.Starred) for one in node.args)
            ):
                raise _NotATwin
            self.calls.add(node.func.id)
            for one in node.args:
                self.value(one, given)
            return
        raise _NotATwin

    def test(self, node: ast.expr, given: "set[str]") -> None:
        if isinstance(node, ast.Compare):
            if len(node.ops) != 1 or type(node.ops[0]) not in _COMPARISONS:
                raise _NotATwin
            self.value(node.left, given)
            self.value(node.comparators[0], given)
            return
        if isinstance(node, ast.BoolOp):
            # Each operand after the first may not be reached, but all of
            # them are tests, and a test gives no name a value.
            for one in node.values:
                self.test(one, given)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            self.test(node.operand, given)
            return
        self.value(node, given)


class _Kinds:
    """Says, for one function, whether each name is an integer or a float.

    A parameter is an integer: a twin is entered only with integers. A local
    is whatever it is assigned, and has to be the same thing at every
    assignment - a C variable is one or the other. What the function answers
    is one kind too. `None` stands for "not known yet": what a call answers
    is not known until the function called has been read, and it may be this
    one.
    """

    def __init__(self, node: ast.FunctionDef, answers: "dict[str, str]") -> None:
        self.node = node
        self.answers = answers
        self.names: "dict[str, str]" = {name: "i" for name in _parameters(node) or []}
        self.answer: "str | None" = None

    def settle(self, name: str, kind: "str | None") -> bool:
        if kind is None:
            return False
        held = self.names.get(name)
        if held is None:
            self.names[name] = kind
            return True
        if held != kind:
            raise _NotATwin
        return False

    def read(self) -> None:
        changed = True
        while changed:
            changed = False
            for inner in ast.walk(self.node):
                if isinstance(inner, ast.Assign):
                    target = inner.targets[0]
                    assert isinstance(target, ast.Name)
                    changed |= self.settle(target.id, self.kind(inner.value))
                elif isinstance(inner, ast.AugAssign):
                    assert isinstance(inner.target, ast.Name)
                    worked = self.kind(
                        ast.BinOp(
                            ast.Name(inner.target.id, ast.Load()), inner.op, inner.value
                        )
                    )
                    changed |= self.settle(inner.target.id, worked)
                elif isinstance(inner, ast.Return) and inner.value is not None:
                    worked = self.kind(inner.value)
                    if worked is not None:
                        if self.answer is None:
                            self.answer = worked
                            changed = True
                        elif self.answer != worked:
                            raise _NotATwin
                elif isinstance(inner, ast.Call):
                    # Wherever it is written - a test, an argument - what
                    # it is handed is read, so a float handed on is seen.
                    self.kind(inner)

    def kind(self, node: ast.expr) -> "str | None":
        if isinstance(node, ast.Constant):
            return "i" if type(node.value) is int else "f"
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if isinstance(node, ast.BinOp):
            left, right = self.kind(node.left), self.kind(node.right)
            if isinstance(node.op, _INTEGER_ONLY):
                if "f" in (left, right):
                    raise _NotATwin
                return None if None in (left, right) else "i"
            if isinstance(node.op, ast.Div) or "f" in (left, right):
                return "f"
            return None if None in (left, right) else "i"
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                raise _NotATwin
            return self.kind(node.operand)
        if isinstance(node, ast.IfExp):
            first, second = self.kind(node.body), self.kind(node.orelse)
            if None in (first, second):
                return None
            if first != second:
                raise _NotATwin
            return first
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            for one in node.args:
                if self.kind(one) == "f":
                    # A twin takes integers. One handed a float is the
                    # ordinary function's to answer.
                    raise _NotATwin
            return self.answers.get(node.func.id)
        raise _NotATwin


class Found:
    """One function a twin is written for: its tree and the kind of each name."""

    def __init__(self, node: ast.FunctionDef, names: "dict[str, str]", answer: str) -> None:
        self.node = node
        self.names = names
        self.answer = answer


def find(tree: ast.Module, known: "dict[str, tuple[int, int]]") -> "dict[str, Found]":
    """The functions of `tree` a twin can be written for.

    `known` is what the emitter already calls directly: a module-level `def`
    whose name nothing else binds, with a plain parameter list. Only among
    those can a call written `name(...)` be known to mean this function.
    """

    nodes = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in known
        and _parameters(node) is not None
        and not node.decorator_list
    }
    for name in list(nodes):
        node = nodes[name]
        for inner in ast.walk(node):
            if isinstance(inner, (ast.Global, ast.Nonlocal)):
                nodes.pop(name, None)
                break
    calls: "dict[str, set[str]]" = {}
    counts = {name: len(_parameters(node) or ()) for name, node in nodes.items()}
    changed = True
    while changed:
        changed = False
        calls = {}
        for name in list(nodes):
            reader = _Reader(nodes[name], set(nodes))
            try:
                reader.read()
                for inner in ast.walk(nodes[name]):
                    if (
                        isinstance(inner, ast.Call)
                        and isinstance(inner.func, ast.Name)
                        and inner.func.id in counts
                        and len(inner.args) != counts[inner.func.id]
                    ):
                        # The wrong number of arguments is a TypeError, and
                        # the ordinary function is where that is raised.
                        raise _NotATwin
            except _NotATwin:
                del nodes[name]
                changed = True
                continue
            calls[name] = reader.calls
    while True:
        answers: "dict[str, str]" = {}
        kinds: "dict[str, _Kinds]" = {}
        dropped = False
        settled = False
        while not settled and not dropped:
            settled = True
            for name in list(nodes):
                reader = _Kinds(nodes[name], answers)
                try:
                    reader.read()
                except _NotATwin:
                    del nodes[name]
                    dropped = True
                    break
                kinds[name] = reader
                if reader.answer is not None and answers.get(name) != reader.answer:
                    answers[name] = reader.answer
                    settled = False
        if not dropped:
            for name in list(nodes):
                reader = kinds[name]
                stored = {
                    inner.id
                    for inner in ast.walk(nodes[name])
                    if isinstance(inner, ast.Name)
                }
                if reader.answer is None or any(
                    one not in reader.names for one in stored if one not in nodes
                ):
                    # Never settled: a function that only ever answers what
                    # it calls itself for, and so answers nothing.
                    del nodes[name]
                    dropped = True
        if not dropped:
            return {
                name: Found(nodes[name], kinds[name].names, kinds[name].answer)
                for name in nodes
            }
        # One that went takes with it every function that called it.
        changed = True
        while changed:
            changed = False
            for name in list(nodes):
                for inner in ast.walk(nodes[name]):
                    if (
                        isinstance(inner, ast.Call)
                        and isinstance(inner.func, ast.Name)
                        and inner.func.id not in nodes
                        and inner.func.id in calls.get(name, ())
                    ):
                        del nodes[name]
                        changed = True
                        break


class _Writer:
    """Writes one twin.

    Every expression is worked out into a C variable or a constant, and what
    comes back is that spelling with its kind beside it: ``"i"`` for a
    `long long`, ``"f"`` for a `double`.
    """

    def __init__(self, prefix: str, found: Found, answers: "dict[str, str]") -> None:
        self.prefix = prefix
        self.found = found
        self.node = found.node
        self.answers = answers
        self.parameters = _parameters(self.node) or []
        self.lines: "list[str]" = []
        self.words = 0
        self.doubles = 0
        self.loops = False
        self.locals = sorted(set(found.names) - set(self.parameters))

    def emit(self, line: str, indent: int) -> None:
        self.lines.append("    " * indent + line)

    def fresh(self, kind: str = "i") -> str:
        if kind == "f":
            self.doubles += 1
            return f"_d{self.doubles}"
        self.words += 1
        return f"_w{self.words}"

    @staticmethod
    def held(name: str) -> str:
        return f"x_{name}"

    @staticmethod
    def as_double(worked: "tuple[str, str]") -> str:
        spelled, kind = worked
        return spelled if kind == "f" else f"(double){spelled}"

    def exact(self, worked: "tuple[str, str]", indent: int) -> None:
        """Decline unless an integer about to be read as a float is one exactly."""

        spelled, kind = worked
        if kind == "i":
            self.emit(
                f"if ({spelled} > {_EXACT}LL || {spelled} < -{_EXACT}LL) goto _declined;",
                indent,
            )

    def arithmetic(
        self, kind: str, first: "tuple[str, str]", second: "tuple[str, str]", indent: int
    ) -> "tuple[str, str]":
        if kind == "true" or "f" in (first[1], second[1]):
            return self.floating(kind, first, second, indent)
        left, right = first[0], second[0]
        out = self.fresh()
        if kind in ("&", "|", "^"):
            self.emit(f"{out} = {left} {kind} {right};", indent)
        elif kind == "add":
            self.emit(
                f"{out} = (long long)((unsigned long long){left} + (unsigned long long){right});",
                indent,
            )
            self.emit(
                f"if ((({left} ^ {out}) & ({right} ^ {out})) < 0) goto _declined;", indent
            )
        elif kind == "sub":
            self.emit(
                f"{out} = (long long)((unsigned long long){left} - (unsigned long long){right});",
                indent,
            )
            self.emit(
                f"if ((({left} ^ {right}) & ({left} ^ {out})) < 0) goto _declined;", indent
            )
        elif kind == "mul":
            # Two factors that each fit thirty-one bits cannot overflow; any
            # other pair is asked the slow way, by dividing the product back.
            self.emit(
                f"{out} = (long long)((unsigned long long){left} * (unsigned long long){right});",
                indent,
            )
            self.emit(
                f"if ({left} > 2147483647LL || {left} < -2147483647LL || "
                f"{right} > 2147483647LL || {right} < -2147483647LL) {{",
                indent,
            )
            self.emit(
                f"if ({left} == -1 || {right} == -1) {{ "
                f"if ({left} == (-9223372036854775807LL - 1) || "
                f"{right} == (-9223372036854775807LL - 1)) goto _declined; }}",
                indent + 1,
            )
            self.emit(
                f"else if ({right} != 0 && {out} / {right} != {left}) goto _declined;",
                indent + 1,
            )
            self.emit("}", indent)
        else:
            # Python rounds a quotient down and gives the remainder the sign
            # of the divisor; C rounds toward zero. Dividing by zero is an
            # error only the ordinary function can raise.
            self.emit(
                f"if ({right} == 0 || ({right} == -1 && "
                f"{left} == (-9223372036854775807LL - 1))) goto _declined;",
                indent,
            )
            remainder = self.fresh()
            self.emit(f"{out} = {left} / {right};", indent)
            self.emit(f"{remainder} = {left} % {right};", indent)
            self.emit(
                f"if ({remainder} != 0 && (({remainder} < 0) != ({right} < 0))) "
                f"{{ {out} = {out} - 1; {remainder} = {remainder} + {right}; }}",
                indent,
            )
            if kind == "mod":
                return remainder, "i"
        return out, "i"

    def floating(
        self, kind: str, first: "tuple[str, str]", second: "tuple[str, str]", indent: int
    ) -> "tuple[str, str]":
        """`+`, `-`, `*` and `/` where the answer is a float.

        A double's arithmetic is the same in C as in Python, which is C's.
        Two things are not: dividing by zero raises, and one integer divided
        by another is the quotient of the two *numbers*, rounded once - so
        two integers too large to be doubles exactly are not divided here.
        """

        out = self.fresh("f")
        if kind == "true":
            if first[1] == "i" and second[1] == "i":
                self.exact(first, indent)
                self.exact(second, indent)
            self.emit(f"if ({second[0]} == 0) goto _declined;", indent)
        sign = {"add": "+", "sub": "-", "mul": "*", "true": "/"}[kind]
        self.emit(
            f"{out} = {self.as_double(first)} {sign} {self.as_double(second)};", indent
        )
        return out, "f"

    def value(self, node: ast.expr, indent: int) -> "tuple[str, str]":
        if isinstance(node, ast.Constant):
            if type(node.value) is int:
                return (
                    f"{node.value}LL" if node.value >= 0 else f"({node.value}LL)"
                ), "i"
            return f"(double)({node.value!r})", "f"
        if isinstance(node, ast.Name):
            return self.held(node.id), self.found.names[node.id]
        if isinstance(node, ast.BinOp):
            left = self.value(node.left, indent)
            right = self.value(node.right, indent)
            return self.arithmetic(_ARITHMETIC[type(node.op)], left, right, indent)
        if isinstance(node, ast.UnaryOp):
            operand = self.value(node.operand, indent)
            if isinstance(node.op, ast.UAdd):
                return operand
            out = self.fresh(operand[1])
            if operand[1] == "i":
                self.emit(
                    f"if ({operand[0]} == (-9223372036854775807LL - 1)) goto _declined;",
                    indent,
                )
            self.emit(f"{out} = -{operand[0]};", indent)
            return out, operand[1]
        if isinstance(node, ast.IfExp):
            chosen = self.test(node.test, indent)
            self.emit(f"if ({chosen}) {{", indent)
            mark = len(self.lines)
            first = self.value(node.body, indent + 1)
            out = self.fresh(first[1])
            self.emit(f"{out} = {first[0]};", indent + 1)
            self.emit("} else {", indent)
            second = self.value(node.orelse, indent + 1)
            self.emit(f"{out} = {second[0]};", indent + 1)
            self.emit("}", indent)
            _ = mark
            return out, first[1]
        assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        arguments = [self.value(one, indent)[0] for one in node.args]
        kind = self.answers[node.func.id]
        out = self.fresh(kind)
        handed = "".join(f"{one}, " for one in arguments)
        self.emit(
            f"{out} = t_{self.prefix}{node.func.id}({handed}_depth + 1, _twin);", indent
        )
        self.emit("if (_twin->declined) goto _declined;", indent)
        return out, kind

    def test(self, node: ast.expr, indent: int) -> str:
        if isinstance(node, ast.Compare):
            left = self.value(node.left, indent)
            right = self.value(node.comparators[0], indent)
            out = self.fresh()
            sign = _COMPARISONS[type(node.ops[0])]
            if left[1] == right[1] == "i":
                self.emit(f"{out} = ({left[0]} {sign} {right[0]});", indent)
            else:
                # An integer beside a float is compared as the number it is.
                self.exact(left, indent)
                self.exact(right, indent)
                self.emit(
                    f"{out} = ({self.as_double(left)} {sign} {self.as_double(right)});",
                    indent,
                )
            return out
        if isinstance(node, ast.BoolOp):
            out = self.fresh()
            first = self.test(node.values[0], indent)
            self.emit(f"{out} = {first};", indent)
            depth = indent
            for one in node.values[1:]:
                # `and` goes on while the answer so far is true; `or` while
                # it is false.
                going = out if isinstance(node.op, ast.And) else f"!{out}"
                self.emit(f"if ({going}) {{", depth)
                depth += 1
                inner = self.test(one, depth)
                self.emit(f"{out} = {inner};", depth)
            while depth > indent:
                depth -= 1
                self.emit("}", depth)
            return out
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            inner = self.test(node.operand, indent)
            out = self.fresh()
            self.emit(f"{out} = !{inner};", indent)
            return out
        worked = self.value(node, indent)
        out = self.fresh()
        self.emit(f"{out} = ({worked[0]} != 0);", indent)
        return out

    def statements(self, body: "list[ast.stmt]", indent: int) -> None:
        for statement in body:
            self.statement(statement, indent)

    def statement(self, node: ast.stmt, indent: int) -> None:
        if isinstance(node, ast.Pass) or isinstance(node, ast.Expr):
            return
        if isinstance(node, ast.Return):
            assert node.value is not None
            worked = self.value(node.value, indent)
            self.emit(f"_answer = {worked[0]};", indent)
            self.emit("goto _done;", indent)
            return
        if isinstance(node, ast.Assign):
            target = node.targets[0]
            assert isinstance(target, ast.Name)
            worked = self.value(node.value, indent)
            self.emit(f"{self.held(target.id)} = {worked[0]};", indent)
            return
        if isinstance(node, ast.AugAssign):
            assert isinstance(node.target, ast.Name)
            name = node.target.id
            held = (self.held(name), self.found.names[name])
            # The target is read before the right side is worked out, and
            # nothing on the right side can assign to it.
            right = self.value(node.value, indent)
            worked = self.arithmetic(_ARITHMETIC[type(node.op)], held, right, indent)
            self.emit(f"{held[0]} = {worked[0]};", indent)
            return
        if isinstance(node, ast.If):
            chosen = self.test(node.test, indent)
            self.emit(f"if ({chosen}) {{", indent)
            self.statements(node.body, indent + 1)
            if node.orelse:
                self.emit("} else {", indent)
                self.statements(node.orelse, indent + 1)
            self.emit("}", indent)
            return
        if isinstance(node, ast.While):
            self.loops = True
            self.emit("while (1) {", indent)
            # The same turn the ordinary loop takes: it is where another
            # thread, a signal and the collector get their chance.
            self.emit(
                "if (++_py2bin_gc_turns >= 256) _py2bin_gc_turn();", indent + 1
            )
            going = self.test(node.test, indent + 1)
            self.emit(f"if (!{going}) break;", indent + 1)
            self.statements(node.body, indent + 1)
            self.emit("}", indent)
            return
        if isinstance(node, ast.Break):
            self.emit("break;", indent)
            return
        assert isinstance(node, ast.Continue)
        self.emit("continue;", indent)

    @staticmethod
    def c_type(kind: str) -> str:
        return "double" if kind == "f" else "long long"

    def signature(self) -> str:
        handed = "".join(f"long long {self.held(name)}, " for name in self.parameters)
        return (
            f"static {self.c_type(self.found.answer)} t_{self.prefix}{self.node.name}"
            f"({handed}long long _depth, struct _py2bin_twin *_twin)"
        )

    def written(self) -> "list[str]":
        self.statements(list(self.node.body), 1)
        out = [self.signature() + " {"]
        out.append(f"    {self.c_type(self.found.answer)} _answer = 0;")
        for name in self.locals:
            out.append(
                f"    {self.c_type(self.found.names[name])} {self.held(name)} = 0;"
            )
        for number in range(1, self.words + 1):
            out.append(f"    long long _w{number} = 0;")
        for number in range(1, self.doubles + 1):
            out.append(f"    double _d{number} = 0;")
        # A level deeper than any so far is one the interpreter is asked
        # about, once: it is what says the stack has room, and a twin that
        # went as deep as it liked would answer where Python raises.
        out.append("    if (_depth > _twin->told) {")
        out.append('        if (Py_EnterRecursiveCall("")) {')
        out.append("            PyErr_Clear();")
        out.append("            _twin->declined = 1;")
        out.append("            return 0;")
        out.append("        }")
        out.append("        ++_twin->told;")
        out.append("    }")
        out.extend(self.lines)
        # Off the end is `return None`, which is not a number.
        out.append("_declined:")
        out.append("    _twin->declined = 1;")
        out.append("    _answer = 0;")
        out.append("_done:")
        out.append("    return _answer;")
        out.append("}")
        return out


class Twins:
    """The twins of one module: their C, and the way into each."""

    def __init__(self, prefix: str, nodes: "dict[str, Found]") -> None:
        self.prefix = prefix
        self.nodes = nodes
        self.loops = False
        self._bodies: "list[str]" = []
        answers = {name: found.answer for name, found in nodes.items()}
        for found in nodes.values():
            writer = _Writer(prefix, found, answers)
            self._bodies.extend(writer.written())
            self._bodies.append("")
            self.loops = self.loops or writer.loops
        self._signatures = [
            _Writer(prefix, found, answers).signature() + ";"
            for found in nodes.values()
        ]

    def __contains__(self, name: str) -> bool:
        return name in self.nodes

    def __bool__(self) -> bool:
        return bool(self.nodes)

    def storage(self) -> "list[str]":
        """What stands at file scope ahead of every function."""

        out = [
            f"static int _py2bin_twin_tries_{self.prefix}{name} = {_PATIENCE};"
            for name in self.nodes
        ]
        out.extend(self._signatures)
        return out

    def bodies(self) -> "list[str]":
        return list(self._bodies)

    def entry(self, name: str, is_exact_int) -> "list[str]":
        """C for the top of the ordinary function: try the twin first.

        `is_exact_int` spells the test for one object. The ordinary function
        has told the interpreter about its own level already, and gives that
        back before it answers.
        """

        found = self.nodes[name]
        parameters = _parameters(found.node) or []
        tries = f"_py2bin_twin_tries_{self.prefix}{name}"
        exact = "".join(f" && {is_exact_int('p_' + one)}" for one in parameters)
        out = [f"if ({tries} > 0{exact}) {{"]
        out.append("    struct _py2bin_twin _entered;")
        floats = found.answer == "f"
        out.append(f"    {'double' if floats else 'long long'} _twin_answer;")
        out.append("    int _twin_fits = 1;")
        for one in parameters:
            out.append(f"    long long _twin_{one} = 0;")
        for one in parameters:
            out.append(f"    _twin_{one} = PyLong_AsLongLong(p_{one});")
            out.append(
                f"    if (_twin_{one} == -1 && PyErr_Occurred()) "
                "{ PyErr_Clear(); _twin_fits = 0; }"
            )
        out.append("    if (_twin_fits) {")
        out.append("        _entered.declined = 0;")
        out.append("        _entered.told = 0;")
        handed = "".join(f"_twin_{one}, " for one in parameters)
        out.append(
            f"        _twin_answer = t_{self.prefix}{name}({handed}1, &_entered);"
        )
        out.append(
            "        while (_entered.told > 0) "
            "{ Py_LeaveRecursiveCall(); --_entered.told; }"
        )
        out.append("        if (!_entered.declined) {")
        out.append("            Py_LeaveRecursiveCall();")
        made = "PyFloat_FromDouble" if floats else "PyLong_FromLongLong"
        out.append(f"            return {made}(_twin_answer);")
        out.append("        }")
        out.append(f"        --{tries};")
        out.append("    }")
        out.append("}")
        return out
