"""Rewrite a generator function into a class whose `__next__` is a state machine.

A generator has to stop in the middle of itself and carry on later from the
same place, which a compiled C function cannot do: it has one entry and its
locals live on a stack frame that ends when it returns. CPython manages it by
keeping a frame object alive across the suspension. Nothing in the vetted C-API
table hands out a frame, so this tier cannot borrow that trick.

What it can do is the trick every language without coroutines uses: turn the
function inside out. The body is cut into blocks at each `yield`, the blocks are
numbered, and the whole thing becomes a loop that dispatches on which block to
run next. Locals stop being locals and become attributes, because they have to
outlive a `return`. So::

    def counter(limit):
        n = 0
        while n < limit:
            yield n
            n = n + 1

becomes, before anything is compiled::

    class _py2bin_gen_counter:
        def __init__(self, limit):
            self._py2bin_state = 0
            self.limit = limit
            self.n = None
        def __iter__(self):
            return self
        def __next__(self):
            while True:
                if self._py2bin_state == 0:
                    self.n = 0
                    self._py2bin_state = 1
                    continue
                ...

    def counter(limit):
        return _py2bin_gen_counter(limit)

and the class is compiled by the machinery that already compiles classes. There
is no new C, no new entry point, and no interpreter reached for at run time -
the generator is machine code like everything else, and the state it resumes
from is a number in an attribute.

What is accepted is stated rather than discovered: `yield` as a statement, in
straight-line code, `if`/`else`, `while` and `for`. A `yield` whose value is
used (`x = yield`) needs `send`, and a `yield` inside `try` or `with` needs the
handler to survive the suspension; both are refused by name rather than
mistranslated.
"""

from __future__ import annotations

import ast
import copy

from .capi_cells import _Named, _bound_here

#: The attribute holding the block to resume at, or 0 before the first, -1
#: after the last and RUNNING in between. Prefixed because it shares a
#: namespace with the function's own locals, which become attributes too.
STATE = "_py2bin_state"
#: Where a `for` loop keeps the iterator it is walking, one per loop.
ITERATOR = "_py2bin_iter"
#: What `send` was given, which a resumed `x = yield` reads.
SENT = "_py2bin_sent"
#: What `throw` was given, to raise where the machine was suspended.
THROWN = "_py2bin_thrown"
#: The state while the body runs, which a second `next` from inside it meets.
RUNNING = -2
#: What a `return` answers, kept while the cleanups on the way out run.
ANSWER = "_py2bin_answer"
#: What nothing in a program can be: an exhausted iterator's answer, and what
#: is left for a cleanup by a jump that is only passing through it.
ABSENT = "_py2bin_absent"
#: In front of every name the function binds, on the object that runs it. The
#: machine has methods of its own there, and `send` and `close` are ordinary
#: names for a parameter: `async def app(scope, receive, send)`.
_HELD = "_py2bin_at_"


#: The block to run next, while the machine runs: a jump is an assignment to a
#: local, and only a suspension writes to the object.
_WHERE = "_py2bin_where"
#: What it is about to hand out, worked out while the machine still runs.
_OUT = "_py2bin_out"


def _slot(name: str) -> str:
    """The attribute a name of the function's is kept under."""

    return name if name.startswith("_py2bin") else _HELD + name


def _suspends(body: list[ast.stmt]) -> bool:
    """Whether these statements stop in the middle of themselves."""
    return any(
        isinstance(inner, (ast.Yield, ast.YieldFrom, ast.Await))
        for node in body
        for inner in ast.walk(node)
    )


class GeneratorRewriteError(Exception):
    """A generator shape this transformation does not express."""

    def __init__(self, node: ast.AST, message: str) -> None:
        super().__init__(message)
        self.node = node
        self.message = message


def is_generator(node: ast.FunctionDef) -> bool:
    """True when this function's own body yields.

    A `yield` inside a nested function belongs to that function, so the walk
    stops at anything that introduces a scope of its own.
    """

    return any(_yields(statement) for statement in node.body)


#: What the machine is waiting on, while it is: a `yield from` hands every step
#: to it. Empty once that has answered.
WAITS = "_py2bin_waits"


def _stops(node: "ast.AST | None") -> bool:
    """Whether working this expression out suspends the function it is in."""

    if node is None or isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
    ):
        return False
    if isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom)):
        return True
    return any(_stops(child) for child in ast.iter_child_nodes(node))


class _Hoister:
    """Lift `await`, `yield` and `yield from` out of expressions.

    `total = total + await f(x)` has to become two statements, because the
    expansion of an `await` is a loop and a loop is not an expression. The
    lifted value goes into a temporary that the statement then reads.

    What was to be worked out before it goes too: Python works an expression
    out from the left, so in `take(a.pop(), await b())` the `pop` comes first,
    and in `self.n + await more()` it is the `n` from before the wait that is
    added. Only a plain name or a constant can stay where it is written.

    `and`, `or` and `a if c else b` may not reach the part that waits, so
    each becomes the `if` it means.
    """

    def __init__(self) -> None:
        self.count = 0
        self.lifted: list[ast.stmt] = []

    def _name(self) -> str:
        self.count += 1
        return f"_py2bin_await{self.count}"

    def _put(self, name: str, value: ast.expr) -> None:
        self.lifted.append(
            ast.fix_missing_locations(
                ast.copy_location(
                    ast.Assign(
                        targets=[ast.Name(id=name, ctx=ast.Store())], value=value
                    ),
                    value,
                )
            )
        )

    def lift(self, node: ast.expr) -> ast.expr:
        name = self._name()
        self._put(name, node)
        return ast.copy_location(ast.Name(id=name, ctx=ast.Load()), node)

    def settled(self, node: ast.expr) -> ast.expr:
        """`node`, worked out here and now."""

        if isinstance(node, (ast.Constant, ast.Name)):
            return node
        if isinstance(node, ast.Starred):
            node.value = self.settled(node.value)
            return node
        if isinstance(node, ast.Slice):
            for part in ("lower", "upper", "step"):
                if getattr(node, part) is not None:
                    setattr(node, part, self.settled(getattr(node, part)))
            return node
        if isinstance(node, ast.FormattedValue):
            whole = ast.copy_location(ast.JoinedStr(values=[node]), node)
            return ast.copy_location(
                ast.FormattedValue(
                    value=self.lift(whole), conversion=-1, format_spec=None
                ),
                node,
            )
        return self.lift(node)

    def _aside(self, work) -> list[ast.stmt]:
        """What `work` lifts, as statements of their own."""

        before, self.lifted = self.lifted, []
        try:
            work()
            return self.lifted
        finally:
            self.lifted = before

    def _choice(self, test: ast.expr, body, orelse: list[ast.stmt]) -> None:
        self.lifted.append(
            ast.fix_missing_locations(
                ast.copy_location(ast.If(test=test, body=body, orelse=orelse), test)
            )
        )

    def visit(self, node: "ast.expr | None") -> "ast.expr | None":
        if not _stops(node):
            return node
        if isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom)):
            node.value = self.visit(node.value)
            return self.lift(node)
        if isinstance(node, ast.BoolOp):
            held = self._name()

            def reach(at: int) -> None:
                self._put(held, self.visit(node.values[at]))
                if at + 1 == len(node.values):
                    return
                test: ast.expr = ast.copy_location(
                    ast.Name(id=held, ctx=ast.Load()), node
                )
                if isinstance(node.op, ast.Or):
                    test = ast.copy_location(
                        ast.UnaryOp(op=ast.Not(), operand=test), node
                    )
                self._choice(test, self._aside(lambda: reach(at + 1)), [])

            reach(0)
            return ast.copy_location(ast.Name(id=held, ctx=ast.Load()), node)
        if isinstance(node, ast.IfExp):
            test = self.visit(node.test)
            held = self._name()
            arms = [
                self._aside(lambda arm=arm: self._put(held, self.visit(arm)))
                for arm in (node.body, node.orelse)
            ]
            self._choice(test, *arms)
            return ast.copy_location(ast.Name(id=held, ctx=ast.Load()), node)
        parts = self._parts(node)
        last = max(
            index for index, (owner, field) in enumerate(parts)
            if _stops(self._read(owner, field))
        )
        for index, (owner, field) in enumerate(parts[: last + 1]):
            part = self._read(owner, field)
            if part is None:
                continue
            part = self.visit(part)
            if index < last:
                part = self.settled(part)
            if isinstance(field, int):
                owner[field] = part
            else:
                setattr(owner, field, part)
        return node

    @staticmethod
    def _read(owner, field):
        return owner[field] if isinstance(field, int) else getattr(owner, field)

    def _parts(self, node: ast.expr) -> list:
        """What this expression is made of, in the order it is worked out."""

        if isinstance(node, ast.BinOp):
            return [(node, "left"), (node, "right")]
        if isinstance(node, ast.UnaryOp):
            return [(node, "operand")]
        if isinstance(node, ast.Compare):
            for later in node.comparators[1:]:
                if _stops(later):
                    raise GeneratorRewriteError(
                        later,
                        "an `await` or a `yield` past the first comparison of "
                        "a chain, which may not reach it",
                    )
            return [(node, "left"), (node.comparators, 0)]
        if isinstance(node, ast.Call):
            return [
                (node, "func"),
                *((node.args, index) for index in range(len(node.args))),
                *((one, "value") for one in node.keywords),
            ]
        if isinstance(
            node, (ast.Attribute, ast.Starred, ast.NamedExpr)
        ):
            return [(node, "value")]
        if isinstance(node, ast.FormattedValue):
            return [(node, "value"), (node, "format_spec")]
        if isinstance(node, ast.JoinedStr):
            return [(node.values, index) for index in range(len(node.values))]
        if isinstance(node, ast.Subscript):
            return [(node, "value"), (node, "slice")]
        if isinstance(node, ast.Slice):
            return [(node, "lower"), (node, "upper"), (node, "step")]
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return [(node.elts, index) for index in range(len(node.elts))]
        if isinstance(node, ast.Dict):
            return [
                pair
                for index in range(len(node.values))
                for pair in ((node.keys, index), (node.values, index))
            ]
        if isinstance(
            node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
        ):
            raise GeneratorRewriteError(node, "an `await` inside a comprehension")
        raise GeneratorRewriteError(
            node, f"an `await` or a `yield` inside a `{type(node).__name__}`"
        )


#: The bodies a compound statement holds, which are hoisted in their own right.
_NESTED = ("body", "orelse", "finalbody")


def _hoist(body: list[ast.stmt]) -> list[ast.stmt]:
    """Lift awaits out of each statement, and out of the bodies it holds.

    A `while` test runs again on every turn of the loop, so one that waits
    moves inside: `while True:` with the test taken at the top, and its `else`
    in front of the `break` that a false one means.
    """

    out: list[ast.stmt] = []
    for statement in body:
        if isinstance(
            statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            out.append(statement)
            continue
        if isinstance(statement, ast.While) and _stops(statement.test):
            statement = ast.fix_missing_locations(
                ast.copy_location(
                    ast.While(
                        test=ast.Constant(value=True),
                        body=[
                            ast.If(
                                test=ast.UnaryOp(
                                    op=ast.Not(), operand=statement.test
                                ),
                                body=[*statement.orelse, ast.Break()],
                                orelse=[],
                            ),
                            *statement.body,
                        ],
                        orelse=[],
                    ),
                    statement,
                )
            )
        for field in _NESTED:
            held = getattr(statement, field, None)
            if isinstance(held, list) and held and isinstance(held[0], ast.stmt):
                setattr(statement, field, _hoist(held))
        for handler in getattr(statement, "handlers", ()):
            handler.body = _hoist(handler.body)
        for case in getattr(statement, "cases", ()):
            case.body = _hoist(case.body)
        hoister = _Hoister()
        rebuilt = _hoist_head(statement, hoister)
        out.extend(hoister.lifted)
        out.extend(rebuilt)
    return out


def _hoist_head(statement: ast.stmt, hoister: "_Hoister") -> list[ast.stmt]:
    """Hoist out of a statement's own expression, leaving its bodies alone."""

    waits = (ast.Await, ast.Yield, ast.YieldFrom)
    if isinstance(statement, (ast.If, ast.While)):
        statement.test = hoister.visit(statement.test)
    elif isinstance(statement, ast.For):
        statement.iter = hoister.visit(statement.iter)
    elif isinstance(statement, ast.Match):
        statement.subject = hoister.visit(statement.subject)
    elif isinstance(statement, ast.With):
        statement.items[0].context_expr = hoister.visit(
            statement.items[0].context_expr
        )
    elif isinstance(statement, ast.Raise):
        if _stops(statement.cause):
            statement.exc = hoister.settled(hoister.visit(statement.exc))
        statement.exc = hoister.visit(statement.exc)
        statement.cause = hoister.visit(statement.cause)
    elif isinstance(statement, ast.Assert):
        statement.test = hoister.visit(statement.test)
    elif isinstance(statement, ast.AugAssign):
        if not _stops(statement.value) and not _stops(statement.target):
            return [statement]
        # What is there now is read before the wait, and written after.
        target = statement.target
        if isinstance(target, ast.Name):
            statement.value = hoister.visit(statement.value)
            return [statement]
        target.value = hoister.settled(hoister.visit(target.value))
        if isinstance(target, ast.Subscript):
            target.slice = hoister.settled(hoister.visit(target.slice))
        now = copy.deepcopy(target)
        now.ctx = ast.Load()
        held = hoister.lift(now)
        added = hoister.visit(statement.value)
        place = ast.Name(id=held.id, ctx=ast.Store())
        return [
            ast.fix_missing_locations(ast.copy_location(one, statement))
            for one in (
                ast.AugAssign(target=place, op=statement.op, value=added),
                ast.Assign(targets=[target], value=held),
            )
        ]
    elif isinstance(statement, (ast.Expr, ast.Assign, ast.AnnAssign, ast.Return)):
        value = statement.value
        targets = (
            statement.targets if isinstance(statement, ast.Assign)
            else [statement.target] if isinstance(statement, ast.AnnAssign)
            else []
        )
        placed = any(_stops(target) for target in targets)
        if (
            isinstance(value, waits)
            and not placed
            and (
                isinstance(statement, ast.Expr)
                or isinstance(statement, ast.Assign)
                and len(targets) == 1
                and (
                    isinstance(targets[0], ast.Name)
                    or not isinstance(value, ast.Yield)
                )
            )
        ):
            # A shape the machine takes as it is.
            value.value = hoister.visit(value.value)
        else:
            statement.value = hoister.visit(value)
        if placed:
            statement.value = hoister.settled(statement.value)
            for target in targets:
                if isinstance(target, (ast.Attribute, ast.Subscript)):
                    target.value = hoister.settled(hoister.visit(target.value))
                    if isinstance(target, ast.Subscript):
                        target.slice = hoister.visit(target.slice)
                elif _stops(target):
                    raise GeneratorRewriteError(
                        target, "an `await` in one of several places assigned to"
                    )
    return [statement]


class _DelegationRewriter(ast.NodeTransformer):
    """Say what each `await` and `yield from` waits on.

    `yield from x` waits on `iter(x)`, and `await x` on what `x.__await__()`
    answers with. Past that they are the same thing, and the machine takes
    both as a `yield from`.
    """

    def _source(self, value: ast.expr) -> ast.expr:
        if isinstance(value, ast.Await):
            asked: ast.expr = ast.Name(id="_py2bin_awaiting", ctx=ast.Load())
        else:
            asked = _builtin("iter")
        call = ast.Call(func=asked, args=[value.value], keywords=[])
        return ast.fix_missing_locations(
            ast.copy_location(ast.YieldFrom(value=call), value)
        )

    def _whole(self, node):
        if isinstance(node.value, (ast.YieldFrom, ast.Await)):
            node.value = self._source(node.value)
            return node
        return self.generic_visit(node)

    visit_Expr = _whole
    visit_Assign = _whole

    def visit_YieldFrom(self, node: ast.YieldFrom) -> ast.AST:
        raise GeneratorRewriteError(
            node, "a `yield from` in an expression this does not expand"
        )

    def visit_Await(self, node: ast.Await) -> ast.AST:
        raise GeneratorRewriteError(
            node, "an `await` in an expression this does not expand"
        )

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


def _yields(node: ast.AST) -> bool:
    """Whether this suspends the function it is written in.

    A nested `def` does not, however many yields are inside it - they belong
    to that function. The walk below already skips a function it meets as a
    *child*; being handed one directly is the same question and was answered
    the other way, so `def outer(): def inner(): yield` made the machine
    treat the inner `def` as a statement containing a yield and refuse it.
    """

    if isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
    ):
        return False
    if isinstance(node, (ast.Yield, ast.YieldFrom)):
        return True
    for child in ast.iter_child_nodes(node):
        if isinstance(
            child,
            (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef),
        ):
            continue
        if _yields(child):
            return True
    return False


class _Leave(ast.stmt):
    """A `break` or a `continue` of a loop that has been cut into blocks.

    `target` is the block it goes to and `depth` how many `try`s were around
    the loop: every one deeper than that is left on the way, and its cleanup
    runs first.
    """

    _fields = ()
    target = -1
    depth = 0


class _Departures(ast.NodeTransformer):
    """Turn each way out of a statement copied across whole into a jump.

    The statement does not suspend, so it stays as written - inside the
    machine's dispatch loop, where a `return` would answer from `__next__`
    and a jump is what is meant.
    """

    def __init__(self, machine: "_Machine") -> None:
        self.machine = machine
        self.inside = 0
        self.guarded = 0

    def visit_Return(self, node: ast.Return) -> list[ast.stmt]:
        return [
            ast.copy_location(part, node)
            for part in self.machine._answer(
                node.value, self.inside > 0, self.guarded > 0
            )
        ]

    def visit__Leave(self, node: _Leave) -> list[ast.stmt]:
        return [
            ast.copy_location(part, node)
            for part in self.machine._depart(node.target, node.depth)
        ]

    def _loop(self, node):
        self.inside += 1
        self.generic_visit(node)
        self.inside -= 1
        return node

    visit_For = _loop
    visit_While = _loop

    def _guard(self, node):
        self.guarded += 1
        self.generic_visit(node)
        self.guarded -= 1
        return node

    visit_Try = _guard
    visit_TryStar = _guard
    visit_With = _guard

    def visit_FunctionDef(self, node):  # a nested function's return is its own
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


class _Matches(ast.NodeTransformer):
    """Cut a `match` that suspends.

    A case holding a `yield` cannot be cut inside the `match`, so the `match`
    only says which case it was and an `if` on that runs the body. A guard
    holding one ends the `match` at its case: the guard is asked after it,
    and where it says no a second `match` goes on with the cases below.
    """

    def __init__(self, guards: bool = False) -> None:
        # Those whose guard suspends are cut first of all, so that the guard
        # is a statement's by the time expressions are taken apart.
        self.guards = guards
        self.count = 0

    def visit_Match(self, node: ast.Match) -> "ast.stmt | list[ast.stmt]":
        self.generic_visit(node)
        asked = [
            number
            for number, case in enumerate(node.cases, 1)
            if self.guards and _stops(case.guard)
        ]
        if not asked and (
            self.guards
            or not any(_yields(one) for case in node.cases for one in case.body)
        ):
            return node
        self.count += 1
        which = f"_py2bin_{'asked' if self.guards else 'case'}{self.count}"
        chain: list[ast.stmt] = []
        for number, case in reversed(list(enumerate(node.cases, 1))):
            chain = [
                ast.If(
                    test=ast.Compare(
                        left=ast.Name(id=which, ctx=ast.Load()),
                        ops=[ast.Eq()],
                        comparators=[ast.Constant(value=number)],
                    ),
                    body=case.body,
                    orelse=chain,
                )
            ]
            case.body = [
                ast.Assign(
                    targets=[ast.Name(id=which, ctx=ast.Store())],
                    value=ast.Constant(value=number),
                )
            ]
        start = ast.Assign(
            targets=[ast.Name(id=which, ctx=ast.Store())],
            value=ast.Constant(value=0),
        )
        tried: "list[ast.stmt]" = [node]
        if asked:
            subject = f"_py2bin_subject{self.count}"

            def named(name: str, value: ast.expr) -> ast.stmt:
                return ast.Assign(
                    targets=[ast.Name(id=name, ctx=ast.Store())], value=value
                )

            def it_is(number: int) -> ast.expr:
                return ast.Compare(
                    left=ast.Name(id=which, ctx=ast.Load()),
                    ops=[ast.Eq()],
                    comparators=[ast.Constant(value=number)],
                )

            def from_case(first: int) -> "list[ast.stmt]":
                """The cases from this one on, cut after the next such guard."""

                last = next((one for one in asked if one >= first), None)
                upto = last if last is not None else len(node.cases)
                part = ast.Match(
                    subject=ast.Name(id=subject, ctx=ast.Load()),
                    cases=node.cases[first - 1 : upto],
                )
                if last is None:
                    return [part]
                guard, node.cases[last - 1].guard = node.cases[last - 1].guard, None
                made: "list[ast.stmt]" = [part]
                if last == len(node.cases):
                    # Nothing is tried after this one, so Python has let go
                    # of the subject by the time the guard is asked.
                    made.append(
                        ast.If(
                            test=it_is(last),
                            body=[named(subject, ast.Constant(value=None))],
                            orelse=[],
                        )
                    )
                made.append(
                    ast.If(
                        test=it_is(last),
                        body=[
                            ast.If(
                                test=ast.UnaryOp(op=ast.Not(), operand=guard),
                                body=[named(which, ast.Constant(value=0))],
                                orelse=[],
                            )
                        ],
                        orelse=[],
                    )
                )
                if last < len(node.cases):
                    made.append(
                        ast.If(test=it_is(0), body=from_case(last + 1), orelse=[])
                    )
                return made

            tried = [
                named(subject, node.subject),
                *from_case(1),
                # Let go of before a case's body runs, as Python does.
                named(subject, ast.Constant(value=None)),
            ]
        return [
            ast.fix_missing_locations(ast.copy_location(one, node))
            for one in (start, *tried, *chain)
        ]

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


class _ExitRewriter(ast.NodeTransformer):
    """Turn `break` and `continue` into jumps to the right block.

    Once a loop has been cut into blocks, the loop no longer exists as a loop -
    what runs is the dispatch loop, and a `break` left as written would leave
    *that*, ending the generator instead of the loop. So each becomes a jump:
    `continue` to the block that tests the condition, `break` to the block
    after it.

    A loop nested inside this one is left alone, because its `break` belongs to
    it. That is why this does not simply walk the whole subtree.
    """

    def __init__(self, depth: int, test: int, after: int) -> None:
        self.depth = depth
        self.test = test
        self.after = after

    def _to(self, block: int, node: ast.stmt) -> ast.stmt:
        leaving = _Leave()
        leaving.target = block
        leaving.depth = self.depth
        return ast.copy_location(leaving, node)

    def visit_Break(self, node: ast.Break) -> ast.stmt:
        return self._to(self.after, node)

    def visit_Continue(self, node: ast.Continue) -> ast.stmt:
        return self._to(self.test, node)

    def visit_For(self, node):
        # Its `else` is outside it: a `break` there is this loop's.
        node.orelse = [self.visit(one) for one in node.orelse]
        return node

    visit_While = visit_For

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


class _Machine:
    """Cuts one function body into numbered blocks."""

    def __init__(self, function: ast.FunctionDef) -> None:
        self.function = function
        #: block number -> the statements that block runs.
        self.blocks: list[list[ast.stmt]] = []
        #: For each block, the `except` clauses that are live while it runs,
        #: innermost last. An exception can only be raised while a block is
        #: executing, so a handler that is re-established on every entry to
        #: every block of the region is a handler that survives the
        #: suspension - which is the whole difficulty with `try` and `yield`.
        self.guards: list[list[tuple[list[ast.ExceptHandler], list[int]]]] = []
        self.region: list[tuple[list[ast.ExceptHandler], list[int]]] = []
        #: Every name the body binds, which becomes an attribute.
        self.names: set[str] = set()
        self.loops = 0
        #: The block that ends the iteration with what `ANSWER` holds, once
        #: something needs one.
        self.finish = -1
        #: Whether a `return` was left inside a loop that was copied whole,
        #: which answers `ABSENT` and has the machine go round again.
        self.goes_round = False
        #: Whether anything here has to run if the generator is dropped.
        self.watches = False

    # --- helpers that build the small AST pieces ------------------------

    def _self(self, attribute: str, store: bool = False) -> ast.Attribute:
        return ast.Attribute(
            value=ast.Name(id="self", ctx=ast.Load()),
            attr=_slot(attribute),
            ctx=ast.Store() if store else ast.Load(),
        )

    def _goto(self, block: int) -> list[ast.stmt]:
        """Set the next block and go round the dispatch loop again."""

        return [_jump(ast.Constant(value=block)), ast.Continue()]

    def _stop(self, value: ast.expr | None = None) -> list[ast.stmt]:
        """End the iteration, carrying a return value if there was one.

        `return v` in a generator is `raise StopIteration(v)`; the value is
        what `yield from` answers with, which is the only way to see it.
        """

        ended = ast.parse(
            f"{_OUT} = None\n"
            f"self.{STATE} = -1\n"
            f"raise StopIteration({_OUT})\n"
        ).body
        # Worked out first: what goes wrong in it goes wrong in the body.
        if value is None:
            del ended[0]
        else:
            ended[0].value = value
        raised = ended[-1]
        raised.exc = (
            _builtin("StopIteration")
            if value is None
            else ast.Call(
                func=_builtin("StopIteration"), args=raised.exc.args, keywords=[]
            )
        )
        return ended

    def _wait(self, value: "ast.expr | None", resume: int) -> list[ast.stmt]:
        """Hand `value` out, and be resumed at that block."""

        out = ast.parse(
            f"{_OUT} = None\nself.{STATE} = {resume}\nreturn {_OUT}\n"
        ).body
        if value is not None:
            out[0].value = value
        return out

    def _set(self, attribute: str, value: ast.expr) -> ast.stmt:
        return ast.Assign(targets=[self._self(attribute, store=True)], value=value)

    def _depart(self, target: int, depth: int) -> list[ast.stmt]:
        """Go to a block outside some of the `try`s around this one.

        Each `finally` on the way runs first, innermost first: it is left
        `ABSENT` where it looks for an exception to put back, and told where
        to go on to.
        """

        through = [
            entry for entry in reversed(self.region[depth:]) if entry[2]
        ]
        jumps: list[ast.stmt] = []
        for index, (_handlers, _entries, _cleanup, leave, pending) in enumerate(
            through
        ):
            onward = through[index + 1][3] if index + 1 < len(through) else target
            jumps.append(self._set(pending, self._self(ABSENT)))
            jumps.append(
                self._set(_onward(leave), ast.Constant(value=onward))
            )
        return jumps + self._goto(through[0][3] if through else target)

    def _answer(
        self, value: "ast.expr | None", inside: bool, guarded: bool
    ) -> list[ast.stmt]:
        """`return value`, from inside whatever is around it here.

        Ending the iteration raises `StopIteration`, and nothing the program
        wrote may see that: raised where the `return` stands, it was caught
        by the program's own `except Exception` and handed to a manager's
        `__exit__` as though the body had failed.
        """

        if not self.region and not guarded:
            return self._stop(value)
        if self.finish < 0:
            self.blocks.append(self._stop(self._self(ANSWER)))
            self.guards.append([])
            self.finish = len(self.blocks) - 1
        jump = [
            self._set(ANSWER, value or ast.Constant(value=None)),
            *self._depart(self.finish, 0),
        ]
        if inside:
            self.goes_round = True
            jump[-2:] = [
                self._set(STATE, jump[-2].value),
                ast.Return(value=self._self(ABSENT)),
            ]
        return jump

    def _new_block(self) -> int:
        self.blocks.append([])
        self.guards.append(list(self.region))
        return len(self.blocks) - 1

    # --- the cut itself ---------------------------------------------------

    def build(self) -> None:
        # One pass at a time, each over a flat list: a rewriter that answers
        # with several statements cannot be fed to the next one directly.
        def pass_over(body: list[ast.stmt], rewriter) -> list[ast.stmt]:
            out: list[ast.stmt] = []
            for statement in body:
                replaced = rewriter.visit(statement)
                out.extend(replaced if isinstance(replaced, list) else [replaced])
            return out

        body = _hoist(pass_over(self.function.body, _Matches(guards=True)))
        body = pass_over(body, _DelegationRewriter())
        body = pass_over(body, _Matches())
        first = self._new_block()
        end = self._emit(body, first)
        self.blocks[end].extend(self._stop())

    def _emit(self, body: list[ast.stmt], block: int) -> int:
        """Emit `body` starting in `block`; answer the block it ends in."""

        for statement in body:
            block = self._statement(statement, block)
        return block

    def _statement(self, statement: ast.stmt, block: int) -> int:
        if isinstance(statement, (ast.AsyncFor, ast.AsyncWith)):
            raise GeneratorRewriteError(
                statement,
                f"an `{type(statement).__name__[5:].lower()}` needs the "
                "asynchronous iteration protocol",
            )
        if isinstance(statement, _Leave):
            self.blocks[block].extend(
                self._depart(statement.target, statement.depth)
            )
            return self._new_block()
        if isinstance(statement, ast.Return):
            self.blocks[block].extend(self._answer(statement.value, False, False))
            return self._new_block()
        if not _yields(statement):
            statement = _Departures(self).visit(statement)
            # Nothing suspends inside it, so it stays exactly as written -
            # only its names are rewritten to attributes, which happens later.
            self.blocks[block].append(statement)
            self._collect(statement)
            return block
        if isinstance(statement, (ast.Expr, ast.Assign)) and isinstance(
            statement.value, ast.YieldFrom
        ):
            # One block that comes back to itself: it hands the step on, and
            # while there is something to wait for it hands out what came.
            step = self._new_block()
            self.blocks[block].append(self._set(WAITS, statement.value.value))
            self.blocks[block].extend(
                ast.parse(f"{SENT} = None\n{THROWN} = None\n").body
            )
            self.blocks[block].extend(self._goto(step))
            self.blocks[step].extend(
                ast.parse(
                    f"{_OUT} = _py2bin_onward(self, {SENT}, {THROWN})\n"
                    f"if self.{WAITS} is not None:\n"
                    f"    self.{STATE} = {step}\n"
                    f"    return {_OUT}\n"
                ).body
            )
            if isinstance(statement, ast.Assign):
                kept = ast.copy_location(
                    ast.Assign(
                        targets=statement.targets,
                        value=ast.Name(id=_OUT, ctx=ast.Load()),
                    ),
                    statement,
                )
                self.blocks[step].append(kept)
                self._collect(kept)
            # Nothing is held past the wait that the program does not hold.
            self.blocks[step].extend(ast.parse(f"{_OUT} = None").body)
            return step
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Yield):
            resume = self._new_block()
            self.blocks[block].extend(self._wait(statement.value.value, resume))
            # A `yield` whose value nobody wanted still suspends, so `throw`
            # has to be able to reach it - the block a resume lands in is
            # wrapped in whatever `try` surrounded the `yield`, which is what
            # puts the exception where the program's own `except` can see it.
            self.blocks[resume].extend(_raise_thrown())
            return resume
        if isinstance(statement, ast.Assign) and isinstance(
            statement.value, ast.Yield
        ):
            if len(statement.targets) != 1 or not isinstance(
                statement.targets[0], ast.Name
            ):
                raise GeneratorRewriteError(
                    statement, "a `yield` assigned to anything but one name"
                )
            target = statement.targets[0].id
            self.names.add(target)
            resume = self._new_block()
            self.blocks[block].extend(self._wait(statement.value.value, resume))
            # `throw` leaves the exception here and resumes; the language
            # says it is raised *at the suspension point*, which is exactly
            # the top of the block a `yield` comes back to.
            self.blocks[resume].extend(_raise_thrown())
            # What `send` put there, which `__next__` leaves as None.
            self.blocks[resume].append(
                ast.Assign(
                    targets=[self._self(target, store=True)],
                    value=ast.Name(id=SENT, ctx=ast.Load()),
                )
            )
            return resume
        if isinstance(statement, ast.If):
            after = self._new_block()
            then = self._new_block()
            otherwise = self._new_block() if statement.orelse else after
            self.blocks[block].append(
                ast.If(
                    test=statement.test,
                    body=self._goto(then),
                    orelse=self._goto(otherwise),
                )
            )
            self.blocks[self._emit(statement.body, then)].extend(self._goto(after))
            if statement.orelse:
                self.blocks[self._emit(statement.orelse, otherwise)].extend(
                    self._goto(after)
                )
            return after
        if isinstance(statement, ast.While):
            test = self._new_block()
            body = self._new_block()
            after = self._new_block()
            over = self._new_block() if statement.orelse else after
            self.blocks[block].extend(self._goto(test))
            self.blocks[test].append(
                ast.If(
                    test=statement.test,
                    body=self._goto(body),
                    orelse=self._goto(over),
                )
            )
            self.blocks[
                self._emit(self._exits(statement.body, test, after), body)
            ].extend(self._goto(test))
            if statement.orelse:
                self.blocks[self._emit(statement.orelse, over)].extend(
                    self._goto(after)
                )
            return after
        if isinstance(statement, ast.For):
            if not isinstance(
                statement.target,
                (ast.Name, ast.Subscript, ast.Attribute, ast.Tuple, ast.List),
            ):
                raise GeneratorRewriteError(
                    statement, "a `for` over this target containing `yield`"
                )
            # Desugared to a while over an explicit iterator, because the
            # iterator has to outlive the suspension and a `for` keeps it
            # somewhere this rewriting cannot reach.
            self.loops += 1
            holder = f"{ITERATOR}{self.loops}"
            self.names.add(holder)
            # A target that is not a plain name is a place rather than a
            # binding - `for cell[0] in ...`, which is what a comprehension
            # whose target a closure captures becomes. It needs no slot on
            # the machine; the assignment goes through it as written.
            if isinstance(statement.target, ast.Name):
                self.names.add(statement.target.id)
            elif isinstance(statement.target, (ast.Tuple, ast.List)):
                # `for k, v in d.items():` - each name the target binds is a
                # name of the function's, kept across the suspension like
                # any other; the unpacking is the assignment below, written
                # as it stands and turned to attributes with everything else.
                for node in ast.walk(statement.target):
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                        self.names.add(node.id)
            probe = f"{holder}_item"
            self.names.add(probe)
            test = self._new_block()
            body = self._new_block()
            after = self._new_block()
            over = self._new_block() if statement.orelse else after
            # However the loop ends, what it walked is let go of there: a
            # generator left by a `break` runs its `finally` at that moment.
            self.blocks[after].extend(
                self._set(one, ast.Constant(value=None)) for one in (probe, holder)
            )
            self.blocks[block].append(
                ast.Assign(
                    targets=[self._self(holder, store=True)],
                    value=ast.Call(
                        func=_builtin("iter"),
                        args=[statement.iter],
                        keywords=[],
                    ),
                )
            )
            self.blocks[block].extend(self._goto(test))
            # `next(it, _py2bin_absent)` rather than catching StopIteration,
            # so that no handler has to survive the suspension.
            self.blocks[test].append(
                ast.Assign(
                    targets=[self._self(probe, store=True)],
                    value=ast.Call(
                        func=_builtin("next"),
                        args=[
                            self._self(holder),
                            ast.Attribute(
                                value=ast.Name(id="self", ctx=ast.Load()),
                                attr="_py2bin_absent",
                                ctx=ast.Load(),
                            ),
                        ],
                        keywords=[],
                    ),
                )
            )
            self.blocks[test].append(
                ast.If(
                    test=ast.Compare(
                        left=self._self(probe),
                        ops=[ast.Is()],
                        comparators=[
                            ast.Attribute(
                                value=ast.Name(id="self", ctx=ast.Load()),
                                attr="_py2bin_absent",
                                ctx=ast.Load(),
                            )
                        ],
                    ),
                    body=self._goto(over),
                    orelse=self._goto(body),
                )
            )
            self.blocks[body].append(
                ast.Assign(
                    targets=[
                        self._self(statement.target.id, store=True)
                        if isinstance(statement.target, ast.Name)
                        else statement.target
                    ],
                    value=self._self(probe),
                )
            )
            self.blocks[
                self._emit(self._exits(statement.body, test, after), body)
            ].extend(self._goto(test))
            if statement.orelse:
                self.blocks[self._emit(statement.orelse, over)].extend(
                    self._goto(after)
                )
            return after
        if isinstance(statement, ast.Try):
            self.watches = True
            if statement.finalbody and statement.handlers:
                # Two, one in the other, which is what the pair means: the
                # cleanup runs whatever becomes of a clause, too.
                inner = ast.copy_location(
                    ast.Try(
                        body=statement.body,
                        handlers=statement.handlers,
                        orelse=statement.orelse,
                        finalbody=[],
                    ),
                    statement,
                )
                statement = ast.copy_location(
                    ast.Try(
                        body=[inner],
                        handlers=[],
                        orelse=[],
                        finalbody=statement.finalbody,
                    ),
                    statement,
                )
            cleanup_body = statement.finalbody
            after = self._new_block()
            # One entry block per clause, outside the region: a handler does
            # not guard itself.
            entries = [self._new_block() for _ in statement.handlers]
            body = self._new_block()
            # The cleanup is a block of its own, reached from every way out -
            # finishing, and raising. A block may suspend, which is what lets
            # the cleanup itself hold a `yield`; inlining it into the handler
            # could not. What was raised is held in a name until the cleanup
            # has run, and put back afterwards.
            leave = after
            pending = None
            if cleanup_body:
                leave = self._new_block()
                pending = f"_py2bin_pending{leave}"
                self.names.add(pending)
                self.names.add(_onward(leave))
            self.blocks[block].extend(self._goto(body))
            if pending is not None:
                self.blocks[block].append(
                    ast.Assign(
                        targets=[ast.Name(id=pending, ctx=ast.Store())],
                        value=ast.Constant(value=None),
                    )
                )
                self.blocks[block][-1], self.blocks[block][-2] = (
                    self.blocks[block][-2],
                    self.blocks[block][-1],
                )
            self.region.append((statement.handlers, entries, cleanup_body, leave, pending))
            self.guards[body] = list(self.region)
            end = self._emit(statement.body, body)
            self.region.pop()
            if cleanup_body:
                # Emitted, not appended: the cleanup may hold a `yield`, and
                # only going through here cuts it into blocks at that point.
                finished = self._emit(
                    [copy.deepcopy(inner) for inner in cleanup_body], leave
                )
                self.blocks[finished].append(
                    ast.If(
                        test=ast.Compare(
                            left=ast.Name(id=pending, ctx=ast.Load()),
                            ops=[ast.IsNot()],
                            comparators=[ast.Constant(value=None)],
                        ),
                        body=[
                            ast.If(
                                test=ast.Compare(
                                    left=ast.Name(id=pending, ctx=ast.Load()),
                                    ops=[ast.Is()],
                                    comparators=[self._self(ABSENT)],
                                ),
                                body=[
                                    _jump(self._self(_onward(leave))),
                                    ast.Continue(),
                                ],
                                orelse=[],
                            ),
                            ast.Raise(
                                exc=ast.Name(id=pending, ctx=ast.Load()),
                                cause=None,
                            )
                        ],
                        orelse=[],
                    )
                )
                self.blocks[finished].extend(self._goto(after))
            if statement.orelse:
                # Outside the clauses: they are not for what goes wrong here.
                otherwise = self._new_block()
                self.blocks[end].extend(self._goto(otherwise))
                end = self._emit(statement.orelse, otherwise)
            self.blocks[end].extend(self._goto(leave))
            for handler, entry in zip(statement.handlers, entries):
                if handler.name:
                    self.names.add(handler.name)
                # A clause here runs in a block of its own, reached after the
                # C `except` that caught the exception has already ended - so
                # nothing had it on record while the clause ran, and
                # `sys.exc_info()` inside one answered None where Python
                # answers with the exception, and a `raise` there was chained
                # to nothing. The record is put on at the top of the block and
                # taken off where the block hands control on.
                self.names.add(_kept(entry))
                self.names.add(_before(entry))
                self.blocks[entry][:0] = ast.parse(
                    f"self.{_before(entry)} = _py2bin_get_handled()\n"
                    f"_py2bin_set_handled(self.{_kept(entry)})\n"
                ).body
                ending = self._emit(handler.body, entry)
                self.blocks[ending].extend(
                    ast.parse(
                        f"_py2bin_set_handled(self.{_before(entry)})\n"
                        + (
                            f"self.{_slot(handler.name)} = None\n"
                            f"del self.{_slot(handler.name)}\n"
                            if handler.name
                            else ""
                        )
                    ).body
                )
                self.blocks[ending].extend(self._goto(leave))
            return after
        raise GeneratorRewriteError(
            statement,
            f"a `{type(statement).__name__.lower()}` containing `yield`",
        )

    def _exits(self, body: list[ast.stmt], test: int, after: int) -> list[ast.stmt]:
        """Rewrite this loop body's own `break`/`continue` into jumps."""

        rewriter = _ExitRewriter(len(self.region), test, after)
        rebuilt: list[ast.stmt] = []
        for statement in body:
            replaced = rewriter.visit(statement)
            if isinstance(replaced, list):
                rebuilt.extend(replaced)
            else:
                rebuilt.append(replaced)
        return rebuilt

    def _collect(self, statement: ast.stmt) -> None:
        for node in ast.walk(statement):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                if node.id not in (_WHERE, _OUT):
                    self.names.add(node.id)
            elif isinstance(node, (ast.Yield, ast.YieldFrom)):
                raise GeneratorRewriteError(
                    node, "a `yield` whose value is used needs `send`"
                )


def _jump(block: ast.expr) -> ast.stmt:
    return ast.Assign(targets=[ast.Name(id=_WHERE, ctx=ast.Store())], value=block)


def _onward(leave: int) -> str:
    """Where a cleanup goes on to when only a jump is passing through it."""

    return f"_py2bin_onward{leave}"


def _caught_on(handler: ast.ExceptHandler, frame: str) -> ast.ExceptHandler:
    """`except E as name:` where `name` is one of the generator's own.

    Bound where the clause begins and unbound however it ends, as the clause
    itself does with a plain name.
    """

    kept = f"{frame}.{_slot(handler.name)}"
    handler.name = "_py2bin_caught_as"
    bound, guarded = ast.parse(
        f"{kept} = _py2bin_caught_as\n"
        f"try:\n    pass\nfinally:\n    {kept} = None\n    del {kept}\n"
    ).body
    for statement in (bound, guarded):
        for one in ast.walk(statement):
            ast.copy_location(one, handler)
    guarded.body = handler.body
    handler.body = [bound, guarded]
    return handler


class _ToAttributes(ast.NodeTransformer):
    """Turn the function's own names into attributes of the instance."""

    def __init__(self, names: set[str]) -> None:
        self.names = names

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if isinstance(node, _Builtin):
            return node
        if isinstance(node, _AsWritten):
            return ast.copy_location(ast.Name(id=node.id, ctx=ast.Load()), node)
        if node.id not in self.names:
            return node
        return ast.copy_location(
            ast.Attribute(
                value=ast.Name(id="self", ctx=ast.Load()),
                attr=_slot(node.id),
                ctx=node.ctx,
            ),
            node,
        )

    def _capture(self, node):
        """What a pattern binds is kept where the rest of the names are."""

        name = node.rest if isinstance(node, ast.MatchMapping) else node.name
        self.generic_visit(node)
        cell = getattr(node, "_py2bin_kept_on", None)
        if isinstance(cell, ast.AST):
            node._py2bin_kept_on = self.visit(cell)
            return node
        if name in self.names:
            node._py2bin_kept_on = ("self", _slot(name))
        return node

    visit_MatchAs = _capture
    visit_MatchStar = _capture
    visit_MatchMapping = _capture

    def visit_ExceptHandler(self, node):
        self.generic_visit(node)
        return _caught_on(node, "self") if node.name in self.names else node

    def visit_Delete(self, node: ast.Delete) -> ast.AST:
        # Read first, which says so where there is nothing to delete.
        read = [
            ast.Expr(value=ast.Name(id=target.id, ctx=ast.Load()))
            for target in node.targets
            if isinstance(target, ast.Name) and target.id in self.names
        ]
        self.generic_visit(node)
        if not read:
            return node
        return ast.fix_missing_locations(
            ast.copy_location(
                ast.If(
                    test=ast.Constant(value=True),
                    body=[*(self.visit(one) for one in read), node],
                    orelse=[],
                ),
                node,
            )
        )

    def _comprehension(self, node):
        """A comprehension's targets are its own, whatever they are called."""

        targets = {
            name.id
            for clause in node.generators
            for name in ast.walk(clause.target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        node.generators[0].iter = self.visit(node.generators[0].iter)
        around, self.names = self.names, self.names - targets
        try:
            for index, clause in enumerate(node.generators):
                if index:
                    clause.iter = self.visit(clause.iter)
                clause.target = self.visit(clause.target)
                clause.ifs = [self.visit(test) for test in clause.ifs]
            for field in ("elt", "key", "value"):
                if getattr(node, field, None) is not None:
                    setattr(node, field, self.visit(getattr(node, field)))
        finally:
            self.names = around
        return node

    visit_ListComp = _comprehension
    visit_SetComp = _comprehension
    visit_DictComp = _comprehension
    visit_GeneratorExp = _comprehension

    def visit_FunctionDef(self, node):
        """A nested scope keeps its own names - but not what is around it.

        A default is worked out where the function is *made*, in this scope
        and with this scope's names, and so are a decorator and a class's
        bases. Left alone with the body, `lambda v, k=k: v + k` in a
        generator looked for a plain `k` when it was made - the very form
        the refusal for a closure over a generator's names tells the author
        to write.
        """

        arguments = getattr(node, "args", None)
        if isinstance(arguments, ast.arguments):
            arguments.defaults = [self.visit(one) for one in arguments.defaults]
            arguments.kw_defaults = [
                None if one is None else self.visit(one)
                for one in arguments.kw_defaults
            ]
        if getattr(node, "decorator_list", None):
            node.decorator_list = [self.visit(one) for one in node.decorator_list]
        if isinstance(node, ast.ClassDef):
            node.bases = [self.visit(one) for one in node.bases]
            for keyword in node.keywords:
                keyword.value = self.visit(keyword.value)
            # And its methods' defaults, which are worked out while the
            # class body runs - in this scope's reach, as a class body is.
            # A function written in a generator that is itself a generator
            # has become a class by now, and what it was handed arrives as
            # the defaults of that class's methods.
            for statement in node.body:
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.visit_FunctionDef(statement)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


class _WithRewriter(ast.NodeTransformer):
    """Turn a `with` that suspends into the try/finally it already means.

    The language defines `with` in terms of a try, and the machine can now cut
    a try into blocks - so the shortest way to let a `with` hold a `yield` is
    to write out what it stands for and let the existing path take it.

    The expansion follows the one in the reference: the manager and its
    `__exit__` are looked up once, on the type, before the body runs, so
    rebinding the name inside the body cannot change which object is left. A
    flag records whether a handler already dealt with an exception, because
    `__exit__` is called once either way and with different arguments.
    """

    def __init__(self) -> None:
        self.count = 0

    def visit_With(self, node: ast.With) -> ast.AST:
        self.generic_visit(node)
        if not _suspends(node.body) and not any(
            _stops(item.context_expr) for item in node.items[1:]
        ):
            return node  # the ordinary compiler does better with these
        body = node.body
        for item in reversed(node.items):
            body = self._expand(item, body)
        return body if len(body) != 1 else body[0]

    def visit_AsyncWith(self, node: ast.AsyncWith) -> ast.AST:
        self.generic_visit(node)
        body = node.body
        for item in reversed(node.items):
            body = self._expand(item, body, awaited=True)
        return body if len(body) != 1 else body[0]

    def visit_AsyncFor(self, node: ast.AsyncFor) -> ast.AST:
        """`async for` written out as a `while` over the iterator.

        Every piece it expands to - a call, an `await` inside a `try`, a flag
        the handler sets - is a shape the machine already cuts into blocks. The
        handler sets a flag rather than breaking, because the rewriter that
        turns `break` into a jump does not reach inside `except` clauses, so a
        `break` there would outlive the loop it belonged to.
        """
        self.generic_visit(node)
        self.count += 1
        iterator = f"_py2bin_aiter{self.count}"
        finished = f"_py2bin_adone{self.count}"

        def name(text: str, store: bool = False) -> ast.Name:
            return ast.Name(id=text, ctx=ast.Store() if store else ast.Load())

        step = ast.Try(
            body=[
                ast.Assign(
                    targets=[node.target],
                    value=ast.Await(
                        value=ast.Call(
                            func=ast.Attribute(
                                value=name(iterator), attr="__anext__",
                                ctx=ast.Load(),
                            ),
                            args=[], keywords=[],
                        )
                    ),
                )
            ],
            handlers=[
                ast.ExceptHandler(
                    type=_builtin("StopAsyncIteration"),
                    name=None,
                    body=[
                        ast.Assign(
                            targets=[name(finished, True)],
                            value=ast.Constant(value=True),
                        )
                    ],
                )
            ],
            orelse=[],
            finalbody=[],
        )
        return [
            ast.Assign(
                targets=[name(iterator, True)],
                value=ast.Call(
                    func=ast.Attribute(
                        value=node.iter, attr="__aiter__", ctx=ast.Load()
                    ),
                    args=[], keywords=[],
                ),
            ),
            ast.Assign(
                targets=[name(finished, True)], value=ast.Constant(value=False)
            ),
            ast.While(
                test=ast.UnaryOp(op=ast.Not(), operand=name(finished)),
                body=[
                    step,
                    ast.If(
                        test=ast.UnaryOp(op=ast.Not(), operand=name(finished)),
                        body=node.body,
                        orelse=[],
                    ),
                ],
                orelse=[],
            ),
            ast.Assign(
                targets=[name(iterator, True)], value=ast.Constant(value=None)
            ),
            # A `break` leaves the flag down, and an `else` is for the rest.
            *(
                [ast.If(test=name(finished), body=node.orelse, orelse=[])]
                if node.orelse
                else []
            ),
        ]

    def _expand(
        self, item: ast.withitem, body: list[ast.stmt], awaited: bool = False
    ) -> list[ast.stmt]:
        self.count += 1
        tag = self.count
        enter_name = "__aenter__" if awaited else "__enter__"
        exit_name = "__aexit__" if awaited else "__exit__"

        def maybe_await(value: ast.expr) -> ast.expr:
            return ast.Await(value=value) if awaited else value

        manager = f"_py2bin_with{tag}"
        leave = f"_py2bin_exit{tag}"
        raised = f"_py2bin_raised{tag}"
        caught = f"_py2bin_error{tag}"

        def name(text: str, store: bool = False) -> ast.Name:
            return ast.Name(
                id=text, ctx=ast.Store() if store else ast.Load()
            )

        def call_exit(arguments: list[ast.expr]) -> ast.expr:
            return maybe_await(
                ast.Call(
                    func=name(leave), args=[name(manager)] + arguments,
                    keywords=[],
                )
            )

        of_type = ast.Call(
            func=_builtin("type"), args=[name(manager)],
            keywords=[],
        )
        head: list[ast.stmt] = [
            ast.Assign(targets=[name(manager, True)], value=item.context_expr),
            ast.Assign(
                targets=[name(leave, True)],
                value=ast.Attribute(value=of_type, attr=exit_name, ctx=ast.Load()),
            ),
        ]
        entered = maybe_await(ast.Call(
            func=ast.Attribute(
                value=ast.Call(
                    func=_builtin("type"),
                    args=[name(manager)], keywords=[],
                ),
                attr=enter_name, ctx=ast.Load(),
            ),
            args=[name(manager)], keywords=[],
        ))
        if item.optional_vars is not None:
            head.append(ast.Assign(targets=[item.optional_vars], value=entered))
        else:
            head.append(ast.Expr(value=entered))
        head.append(
            ast.Assign(targets=[name(raised, True)], value=ast.Constant(value=False))
        )

        nothing = [ast.Constant(value=None)] * 3
        handler = ast.ExceptHandler(
            type=_builtin("BaseException"),
            name=caught,
            body=[
                ast.Assign(
                    targets=[name(raised, True)], value=ast.Constant(value=True)
                ),
                ast.If(
                    test=ast.UnaryOp(
                        op=ast.Not(),
                        operand=call_exit([
                            ast.Call(
                                func=_builtin("type"),
                                args=[name(caught)], keywords=[],
                            ),
                            name(caught),
                            ast.Attribute(
                                value=name(caught), attr="__traceback__",
                                ctx=ast.Load(),
                            ),
                        ]),
                    ),
                    # Named rather than bare: the handler's body becomes a
                    # block of its own and runs after the `except` has been
                    # left, where a bare `raise` has nothing to re-raise.
                    body=[ast.Raise(exc=name(caught), cause=None)],
                    orelse=[],
                ),
            ],
        )
        cleanup = [
            ast.If(
                test=ast.UnaryOp(op=ast.Not(), operand=name(raised)),
                body=[ast.Expr(value=call_exit(nothing))],
                orelse=[],
            )
        ]
        return head + [
            ast.Try(body=body, handlers=[handler], orelse=[], finalbody=cleanup)
        ]


def _refuse_scope_calls(node: ast.FunctionDef) -> None:
    """`locals()` here would answer with the machine's names, not the body's.

    A generator's locals are cut out of it and kept as attributes of the
    object that runs it, so a `locals()` compiled in place looks at that
    object and finds one name: `self`. It answered `{'self': ...}` and a bare
    `dir()` answered `['self']`, which is a wrong answer rather than a
    missing one - the caller has no way to tell.

    Refused with somewhere to go instead. Naming what you want listed works,
    and so does reading the names directly.
    """

    for inner in ast.walk(node):
        if not isinstance(inner, ast.Call) or inner.args or inner.keywords:
            continue
        if not isinstance(inner.func, ast.Name):
            continue
        if inner.func.id not in ("locals", "vars", "dir"):
            continue
        raise GeneratorRewriteError(
            inner,
            f"`{inner.func.id}()` with nothing passed, inside a generator or "
            "`async def` - the body's names are kept on the object that runs "
            "it, so this would answer with that object's names rather than "
            "the body's. Name what you want listed",
        )


def _called(made: ast.ClassDef, kind: str) -> list[ast.stmt]:
    """The machine's class, and what a program is told its objects are.

    The class has a name of this module's choosing, one per function, so that
    two machines never meet. That name is nothing a program wrote, and it
    showed: `type(gen()).__name__` and every message that names the type of
    an object said it. Python calls all of them by what they are.
    """

    said = [
        ast.Assign(
            targets=[
                ast.Attribute(
                    value=ast.Name(id=made.name, ctx=ast.Load()),
                    attr=attribute,
                    ctx=ast.Store(),
                )
            ],
            value=ast.Constant(value=kind),
        )
        for attribute in ("__name__", "__qualname__")
    ]
    for statement in said:
        ast.fix_missing_locations(ast.copy_location(statement, made))
    return [made, *said]


def rewrite(
    node: ast.FunctionDef,
    index: int,
    awaitable: bool = False,
    asynchronous: bool = False,
    qualified: str = "",
) -> tuple[ast.ClassDef, ast.FunctionDef]:
    """The class that runs the generator, and the function that makes one.

    `asynchronous` says this is an async generator: driven by `__aiter__` and
    `__anext__` rather than awaited, with its own yields marked so that the
    step object can tell them from the ones an `await` inside it makes.
    """

    # Every name the signature binds, in the order the maker will hand them
    # over. `*rest` and `**more` need nothing special: by the time the maker
    # runs they are an ordinary tuple and dict in ordinary locals, and the
    # machine stores them like any other parameter. Refusing them refused
    # `async def __aexit__(self, *exc)`, which is how that method is written.
    parameters = _every_parameter(node.args)
    _refuse_scope_calls(node)
    if "self" in parameters:
        # A method's first parameter is spelled the same as the machine's own
        # receiver, and every name the function binds is rewritten to an
        # attribute of that receiver - so the machine's own `self.<state>`
        # was rewritten too, into `self.self.<state>`. The state then lived
        # on the instance rather than on the machine, never advanced, and
        # `list(obj.items())` yielded the first value for ever. Renamed here,
        # before anything is built, so the two never meet.
        node = _Renamed("self", _RECEIVER).visit(node)
        ast.fix_missing_locations(node)
        parameters = _every_parameter(node.args)
    # What the machine is handed when one is made: the parameters, and - for
    # a function written inside a method that reads that method's `self` -
    # the `self` it reads. The same collision as above, arrived at from the
    # other side: the name is not this function's own, so nothing renamed
    # it, and inside the machine `self` is the machine. `def encode(self,
    # codes): return b"".join(c.to_bytes(self.n, "big") for c in codes)`
    # asked the generator object for `n`. The maker is written where the
    # function was, so `self` there is still the method's, and it passes it
    # in beside the parameters under the name the body now reads.
    machine_parameters = list(parameters)
    outer_receiver = False
    if "self" not in parameters and _mentions_as_its_own(node, "self"):
        bound_here = any(
            isinstance(inner, ast.Name)
            and inner.id == "self"
            and isinstance(inner.ctx, (ast.Store, ast.Del))
            for inner in ast.walk(node)
        )
        node = _Renamed("self", _RECEIVER).visit(node)
        ast.fix_missing_locations(node)
        if not bound_here:
            outer_receiver = True
            machine_parameters.append(_RECEIVER)
    if asynchronous:
        # Before the machine is built, and so before the delegation pass turns
        # every `await` into a `yield`: what is marked is what the program
        # wrote, and what is left plain belongs to the event loop.
        # The statements, not the `def`: the pass refuses to descend into a
        # function so that a nested one keeps its own yields, and handing it
        # this one would have it refuse immediately.
        tagger = _TagYields()
        node.body = [tagger.visit(statement) for statement in node.body]
        ast.fix_missing_locations(node)
    node.body = [_WithRewriter().visit(inner) for inner in node.body]
    node.body = [
        statement
        for inner in node.body
        for statement in (inner if isinstance(inner, list) else [inner])
    ]
    ast.fix_missing_locations(node)
    _keep_what_statements_bind(node)
    own = _own_bindings(node)
    first_line = min(
        [node.lineno] + [one.lineno for one in node.decorator_list]
    )
    machine = _Machine(node)
    machine.build()
    # The function's own, and the machine's. What a nested function or a
    # comprehension binds is theirs, and a name declared `global` nobody's.
    machine.names = {
        name for name in machine.names if name.startswith("_py2bin")
    } | own | set(machine_parameters)
    frame = _frame_name(index)
    reaches = _reach_through_the_frame(node, machine.names, frame)
    _refuse_closures_over_locals(node, machine.names)
    rename = _ToAttributes(machine.names)
    arms: list[list[ast.stmt]] = []
    for number in range(len(machine.blocks)):
        body = [rename.visit(statement) for statement in machine.blocks[number]] or [
            ast.Pass()
        ]
        # Innermost first, so the nearest handler is the one that catches.
        for handlers, entries, cleanup_body, leave, pending in reversed(
            machine.guards[number]
        ):
            caught = []
            for handler, entry in zip(handlers, entries):
                # Always named, even where the clause did not name it: the
                # block that runs the clause needs the object to put on
                # record as the one being handled, and this is the only
                # place it is in hand.
                jump: list[ast.stmt] = [
                    ast.Assign(
                        targets=[
                            ast.Attribute(
                                value=ast.Name(id="self", ctx=ast.Load()),
                                attr=_kept(entry),
                                ctx=ast.Store(),
                            )
                        ],
                        value=ast.Name(id="_py2bin_caught", ctx=ast.Load()),
                    )
                ]
                if handler.name:
                    # The caught object outlives this call, so it is kept
                    # where every other local of the generator is kept.
                    jump.append(
                        ast.Assign(
                            targets=[
                                ast.Attribute(
                                    value=ast.Name(id="self", ctx=ast.Load()),
                                    attr=_slot(handler.name),
                                    ctx=ast.Store(),
                                )
                            ],
                            value=ast.Name(id="_py2bin_caught", ctx=ast.Load()),
                        )
                    )
                jump.extend(machine._goto(entry))
                caught.append(
                    ast.ExceptHandler(
                        type=handler.type,
                        name="_py2bin_caught",
                        body=jump,
                    )
                )
            if cleanup_body:
                # A real `finally:` here would fire on the way out of every
                # `yield` too, because a yield returns from __next__. So what
                # was raised is put where the cleanup block can find it, and
                # that block is jumped to - a block may suspend, which is what
                # lets the cleanup hold a `yield` of its own. It puts the
                # exception back when it is done.
                store: list[ast.stmt] = [
                    rename.visit(
                        ast.Assign(
                            targets=[ast.Name(id=pending, ctx=ast.Store())],
                            value=ast.Name(id="_py2bin_caught", ctx=ast.Load()),
                        )
                    )
                ]
                store.extend(machine._goto(leave))
                caught.append(
                    ast.ExceptHandler(
                        type=_builtin("BaseException"),
                        name="_py2bin_caught",
                        body=store,
                    )
                )
            body = [ast.Try(body=body, handlers=caught, orelse=[], finalbody=[])]
        for one in body:
            one._py2bin_alone = True
        arms.append(body)

    def choose(low: int, high: int) -> list[ast.stmt]:
        """The block whose number is in this range, halved until it is one.

        One test after another asked as many questions as the body has
        `yield`s, each inside the last, and a coroutine with a hundred
        `await`s was nested too deep to translate.
        """

        if low == high:
            return arms[low]
        middle = (low + high) // 2
        return [
            ast.If(
                test=ast.Compare(
                    left=ast.Name(id=_WHERE, ctx=ast.Load()),
                    ops=[ast.LtE()],
                    comparators=[ast.Constant(value=middle)],
                ),
                body=choose(low, middle),
                orelse=choose(middle + 1, high),
            )
        ]

    dispatch = choose(0, len(arms) - 1)
    setup: list[ast.stmt] = [
        ast.Assign(
            targets=[
                ast.Attribute(
                    value=ast.Name(id="self", ctx=ast.Load()),
                    attr=STATE,
                    ctx=ast.Store(),
                )
            ],
            value=ast.Constant(value=0),
        ),
        # A sentinel `next` can answer with, so exhaustion is a comparison
        # rather than an exception crossing a suspension point.
        ast.Assign(
            targets=[
                ast.Attribute(
                    value=ast.Name(id="self", ctx=ast.Load()),
                    attr="_py2bin_absent",
                    ctx=ast.Store(),
                )
            ],
            # An empty list rather than `object()`: a fresh object is all
            # this needs, and building one through a *name* meant a program
            # that rebound `object` broke every generator in it. A list
            # literal asks the program's namespace for nothing.
            value=ast.List(elts=[], ctx=ast.Load()),
        ),
    ]
    if asynchronous:
        setup.append(machine._set("_py2bin_hooked", ast.Constant(value=None)))
    for name in sorted(machine.names):
        if name not in machine_parameters and not name.startswith("_py2bin"):
            # Not bound yet, and reading it has to say so.
            continue
        setup.append(
            ast.Assign(
                targets=[
                    ast.Attribute(
                        value=ast.Name(id="self", ctx=ast.Load()),
                        attr=_slot(name),
                        ctx=ast.Store(),
                    )
                ],
                value=(
                    ast.Name(
                        id=_incoming(machine_parameters.index(name)), ctx=ast.Load()
                    )
                    if name in machine_parameters
                    else ast.Constant(value=None)
                ),
            )
        )
    class_name = f"_py2bin_gen{index}_{node.name}"
    kind = _kind(awaitable, asynchronous)
    called = "<genexpr>" if node.name.startswith("_py2bin_ge") else node.name
    escaped = ("StopIteration", "StopAsyncIteration")[: 2 if asynchronous else 1]
    made = ast.ClassDef(
        name=class_name,
        bases=[ast.Name(id=_BASES[kind][0], ctx=ast.Load())],
        keywords=[],
        decorator_list=[],
        type_params=[],
        body=[
            machine_named(called, qualified or called),
            ast.FunctionDef(
                name="__init__",
                # The parameters arrive under names of this machine's own
                # choosing rather than the ones the function gave them. A
                # method's first parameter is `self`, and so is the machine's
                # own receiver - two of them in one signature is not a
                # signature, which is what refused every generator method.
                args=_arguments(
                    [
                        "self",
                        *(_incoming(i) for i in range(len(machine_parameters))),
                    ]
                ),
                body=setup,
                decorator_list=[],
                type_params=[],
                returns=None,
            ),
            # An async generator is not iterable, and saying it was would let
            # `list(agen)` half-work and hand back the marked tuples. It gets
            # `__aiter__` instead, and an `__anext__` that answers with the
            # step object rather than a value.
            *(
                [
                    ast.FunctionDef(
                        name="__aiter__",
                        args=_arguments(["self"]),
                        body=[
                            ast.Return(value=ast.Name(id="self", ctx=ast.Load()))
                        ],
                        decorator_list=[],
                        type_params=[],
                        returns=None,
                    ),
                    ast.FunctionDef(
                        name="__anext__",
                        args=_arguments(["self"]),
                        body=[
                            ast.Return(
                                value=ast.Call(
                                    func=ast.Name(
                                        id="_py2bin_astep", ctx=ast.Load()
                                    ),
                                    args=[ast.Name(id="self", ctx=ast.Load())],
                                    keywords=[],
                                )
                            )
                        ],
                        decorator_list=[],
                        type_params=[],
                        returns=None,
                    ),
                    # The same step object with something to send, the one
                    # that raises at the suspension point instead, and the
                    # shutdown the language pairs with them. All three are
                    # awaited rather than called, which is why each is an
                    # object with an `__await__` and not a method that runs.
                    *ast.parse(
                        "def asend(self, _py2bin_value):\n"
                        "    return _py2bin_astep(self, _py2bin_value)\n"
                        "def athrow(self, _py2bin_exc):\n"
                        "    return _py2bin_athrow(self, _py2bin_exc)\n"
                        "def aclose(self):\n"
                        "    return _py2bin_aclose(self)\n"
                    ).body,
                ]
                if asynchronous
                else [
                    ast.FunctionDef(
                        name="__iter__",
                        args=_arguments(["self"]),
                        body=[
                            ast.Return(value=ast.Name(id="self", ctx=ast.Load()))
                        ],
                        decorator_list=[],
                        type_params=[],
                        returns=None,
                    )
                ]
            ),
            # What `await` asks for. The language defines awaiting an object
            # with `__await__` as delegating to the iterator it answers with,
            # and this state machine is one - so a coroutine is a generator
            # wearing a second name, which is what it is in CPython too.
            *(
                [
                    ast.FunctionDef(
                        name="__await__",
                        args=_arguments(["self"]),
                        body=[
                            ast.Return(value=ast.Name(id="self", ctx=ast.Load()))
                        ],
                        decorator_list=[],
                        type_params=[],
                        returns=None,
                    )
                ]
                if awaitable
                else []
            ),
            # The dispatch itself, shared: `next(g)` is `g.send(None)` in the
            # protocol, and it is the same here - the only difference is what
            # a resumed `x = yield` finds waiting for it.
            ast.FunctionDef(
                name="_py2bin_turn" if machine.goes_round else "_py2bin_run",
                args=ast.parse(
                    f"def _(self, {SENT}=None, {THROWN}=None): pass"
                ).body[0].args,
                body=[
                    # What a closure made in this body reads its names
                    # through: this object, under a name no other
                    # generator's closures use.
                    *(
                        [
                            ast.Assign(
                                targets=[ast.Name(id=frame, ctx=ast.Store())],
                                value=ast.Name(id="self", ctx=ast.Load()),
                            )
                        ]
                        if reaches
                        else []
                    ),
                    *_edges(kind),
                    # Anything that leaves the machine leaves it finished.
                    # A `yield` is a `return` from here and never comes this
                    # way; an exception the body did not catch does, and
                    # Python does not offer a generator that raised a second
                    # chance to raise the same thing again.
                    ast.Try(
                        body=[
                            ast.While(
                                test=ast.Constant(value=True),
                                body=dispatch,
                                orelse=[],
                            )
                        ],
                        handlers=[
                            # The machine ends by raising `StopIteration`
                            # itself, with the state already at the end. One
                            # out of the program's own text is a mistake in
                            # it, and Python will not let that pass for the
                            # end.
                            *ast.parse(
                                "try:\n    pass\n"
                                + "".join(
                                    f"except {one} as _py2bin_wrong:\n"
                                    f"    if self.{STATE} == -1:\n"
                                    f"        raise\n"
                                    f"    self.{STATE} = -1\n"
                                    f"    raise RuntimeError("
                                    f"'{_BASES[kind][1]} raised {one}'"
                                    f") from _py2bin_wrong\n"
                                    for one in escaped
                                )
                            ).body[0].handlers,
                            ast.ExceptHandler(
                                type=_builtin("BaseException"),
                                name=None,
                                body=[
                                    ast.Assign(
                                        targets=[
                                            ast.Attribute(
                                                value=ast.Name(
                                                    id="self", ctx=ast.Load()
                                                ),
                                                attr=STATE,
                                                ctx=ast.Store(),
                                            )
                                        ],
                                        value=ast.Constant(value=-1),
                                    ),
                                    ast.Raise(exc=None, cause=None),
                                ],
                            )
                        ],
                        orelse=[],
                        finalbody=[],
                    ),
                ],
                decorator_list=[],
                type_params=[],
                returns=None,
            ),
            *(
                ast.parse(
                    f"def _py2bin_run(self, {SENT}=None, {THROWN}=None):\n"
                    f"    _py2bin_item = self._py2bin_turn({SENT}, {THROWN})\n"
                    f"    while _py2bin_item is self.{ABSENT}:\n"
                    f"        _py2bin_item = self._py2bin_turn(None, None)\n"
                    f"    return _py2bin_item\n"
                ).body
                if machine.goes_round
                else []
            ),
            *(
                ast.parse(
                    f"def __del__(self):\n"
                    f"    if self.{STATE} > 0:\n"
                    + (
                        "        if self._py2bin_hooked:\n"
                        "            self._py2bin_hooked(self)\n"
                        if asynchronous
                        else "        self.close()\n"
                    )
                ).body
                if machine.watches
                else []
            ),
            # A step with nothing sent and nothing thrown, which is what the
            # machine takes when it is told nothing: no call in between.
            *ast.parse("__next__ = _py2bin_run\n").body,
            # `throw` hands the machine the exception to raise where it waits;
            # `close` is `throw(GeneratorExit)` and the language's rules
            # about what the generator may do with it. Both are written out
            # as Python and compiled like the rest of the class.
            # A generator that has not run yet has nowhere to put what
            # `send` is given: there is no suspended `yield` waiting for it.
            # Python says so; this accepted the value and dropped it.
            *ast.parse(
                f"def send(self, _py2bin_value):\n"
                f"    if _py2bin_value is not None:\n"
                f"        if self.{STATE} == 0:\n"
                f"            raise TypeError("
                f"'can\\'t send non-None value to a just-started {_BASES[kind][1]}')\n"
                f"    return self._py2bin_run(_py2bin_value, None)\n"
            ).body,
            *ast.parse(
                f"def throw(self, _py2bin_exc, _py2bin_value=None, _py2bin_tb=None):\n"
                f"    return self._py2bin_run(None, _py2bin_as_thrown("
                f"_py2bin_exc, _py2bin_value, _py2bin_tb))\n"
                f"def close(self):\n"
                f"    try:\n"
                f"        self.throw(GeneratorExit())\n"
                f"    except GeneratorExit:\n"
                f"        return None\n"
                f"    except StopIteration as _py2bin_ended:\n"
                f"        return _py2bin_ended.value\n"
                f"    raise RuntimeError("
                f"'{_BASES[kind][1]} ignored GeneratorExit')\n"
            ).body,
        ],
    )
    maker = ast.FunctionDef(
        name=node.name,
        args=node.args,
        body=[
            ast.Return(
                value=ast.Call(
                    func=ast.Name(id=class_name, ctx=ast.Load()),
                    args=[
                        *(ast.Name(id=name, ctx=ast.Load()) for name in parameters),
                        *(
                            [ast.Name(id="self", ctx=ast.Load())]
                            if outer_receiver
                            else []
                        ),
                    ],
                    keywords=[],
                )
            )
        ],
        decorator_list=node.decorator_list,
        type_params=[],
        # What the `def` said it answers with. The parameters keep their
        # annotations because the signature is reused as it stands; this one
        # is written separately and was being dropped, so a generator or an
        # `async def` reported every annotation but `return`.
        returns=node.returns,
    )
    for inner in made.body:
        # The machine's own methods stand where the function does, not at the
        # lines of the text they were read from.
        if getattr(inner, "name", "") not in ("_py2bin_run", "_py2bin_turn"):
            for one in ast.walk(inner):
                if isinstance(one, (ast.stmt, ast.expr)):
                    ast.copy_location(one, node)
    for tree in (made, maker):
        ast.fix_missing_locations(ast.copy_location(tree, node))
    for inner in made.body:
        if isinstance(inner, ast.FunctionDef) and inner.name == "_py2bin_run":
            # Asked for its `__code__`, this answers with the function's.
            inner._py2bin_describes = (first_line, called, qualified or called)
    return made, maker


def _kind(awaitable: bool, asynchronous: bool) -> str:
    """What Python calls the object such a function makes."""

    if asynchronous:
        return "async_generator"
    return "coroutine" if awaitable else "generator"


def machine_named(name: str, qualified: str) -> ast.stmt:
    """What the function was called, for its machine to answer with."""

    return ast.parse(f"_py2bin_named = ({name!r}, {qualified!r})").body[0]


#: For each kind of machine: the class it is made from, what a message calls
#: it, what its own attributes start with, the name of its type in `types`,
#: and what it says it is waiting on.
_BASES = {
    "generator": (
        "_py2bin_generator_base", "generator", "gi_", "GeneratorType", "yieldfrom"
    ),
    "coroutine": (
        "_py2bin_coroutine_base", "coroutine", "cr_", "CoroutineType", "await"
    ),
    "async_generator": (
        "_py2bin_async_generator_base", "async generator", "ag_",
        "AsyncGeneratorType", "await",
    ),
}

#: What is the same for every machine, written once. A machine is made from
#: the class of its kind, and is asked here for whatever it does not have:
#: a name of the function's that is not bound yet, and what `inspect` reads.
_SHARED_HELPER = f"""
def _py2bin_as_thrown(_py2bin_exc, _py2bin_value, _py2bin_tb):
    if isinstance(_py2bin_exc, type) and issubclass(_py2bin_exc, BaseException):
        if isinstance(_py2bin_value, _py2bin_exc):
            _py2bin_exc = _py2bin_value
        elif _py2bin_value is None:
            _py2bin_exc = _py2bin_exc()
        elif isinstance(_py2bin_value, tuple):
            _py2bin_exc = _py2bin_exc(*_py2bin_value)
        else:
            _py2bin_exc = _py2bin_exc(_py2bin_value)
    if not isinstance(_py2bin_exc, BaseException):
        raise TypeError(
            "exceptions must be classes or instances deriving from "
            "BaseException, not " + type(_py2bin_exc).__name__
        )
    if _py2bin_tb is not None:
        _py2bin_exc = _py2bin_exc.with_traceback(_py2bin_tb)
    return _py2bin_exc


def _py2bin_awaiting(_py2bin_value):
    _py2bin_ask = getattr(type(_py2bin_value), "__await__", None)
    if _py2bin_ask is not None:
        return _py2bin_ask(_py2bin_value)
    _py2bin_code = getattr(_py2bin_value, "gi_code", None)
    if _py2bin_code is not None and _py2bin_code.co_flags & 256:
        return _py2bin_value
    raise TypeError(
        "'" + type(_py2bin_value).__name__ + "' object can't be awaited"
    )


def _py2bin_onward(_py2bin_owner, _py2bin_sent, _py2bin_thrown):
    # One step of what the machine waits on, and its answer once it has one:
    # what PEP 380 writes `yield from` out as. While a generator delegates it
    # is the other one that is suspended, so closing it has to close that, or
    # its `finally` never runs. `close` and `throw` are asked for by name
    # because a plain iterator has neither, and delegating to one is allowed.
    _py2bin_on = _py2bin_owner.{WAITS}
    if isinstance(_py2bin_thrown, GeneratorExit):
        _py2bin_owner.{WAITS} = None
        _py2bin_ask = getattr(_py2bin_on, "close", None)
        if _py2bin_ask is not None:
            _py2bin_ask()
        raise _py2bin_thrown
    try:
        if _py2bin_thrown is None:
            if _py2bin_sent is None:
                return next(_py2bin_on)
            return _py2bin_on.send(_py2bin_sent)
        _py2bin_ask = getattr(_py2bin_on, "throw", None)
        if _py2bin_ask is not None:
            return _py2bin_ask(_py2bin_thrown)
    except StopIteration as _py2bin_done:
        _py2bin_owner.{WAITS} = None
        return _py2bin_done.value
    except BaseException:
        _py2bin_owner.{WAITS} = None
        raise
    _py2bin_owner.{WAITS} = None
    raise _py2bin_thrown


class _py2bin_seen_frame:

    def __init__(self, _py2bin_owner, _py2bin_code):
        self.f_code = _py2bin_code
        self.f_lineno = _py2bin_code.co_firstlineno
        self.f_back = None
        self.f_locals = {{}}
        for _py2bin_name, _py2bin_value in vars(_py2bin_owner).items():
            if _py2bin_name.startswith({_HELD!r}):
                self.f_locals[_py2bin_name[{len(_HELD)}:]] = _py2bin_value


def _py2bin_code_of(_py2bin_owner):
    _py2bin_kind = type(_py2bin_owner)
    _py2bin_maker = getattr(_py2bin_kind, "_py2bin_maker", None)
    if _py2bin_maker is not None:
        return _py2bin_maker.__code__
    try:
        return _py2bin_kind._py2bin_run.__code__
    except AttributeError:
        return compile("(lambda: (yield))", "<compiled>", "eval").co_consts[
            0
        ].replace(co_name=_py2bin_kind._py2bin_named[0])


def _py2bin_made_by(_py2bin_kind):
    def _py2bin_put(_py2bin_function):
        _py2bin_kind._py2bin_maker = staticmethod(_py2bin_function)
        return _py2bin_function
    return _py2bin_put


def _py2bin_asked(_py2bin_owner, _py2bin_wanted, _py2bin_called, _py2bin_prefix, _py2bin_waits):
    if _py2bin_wanted.startswith({_HELD!r}):
        raise UnboundLocalError(
            "cannot access local variable '" + _py2bin_wanted[{len(_HELD)}:]
            + "' where it is not associated with a value"
        )
    if _py2bin_wanted == "__name__":
        return _py2bin_owner._py2bin_named[0]
    if _py2bin_wanted == "__qualname__":
        return _py2bin_owner._py2bin_named[1]
    if _py2bin_wanted.startswith(_py2bin_prefix):
        _py2bin_asks = _py2bin_wanted[3:]
        _py2bin_at = _py2bin_owner.{STATE}
        if _py2bin_asks == "running":
            return _py2bin_at == {RUNNING}
        if _py2bin_asks == "suspended":
            return _py2bin_at > 0
        if _py2bin_asks == "code":
            return _py2bin_code_of(_py2bin_owner)
        if _py2bin_asks == "frame":
            if _py2bin_at == -1:
                return None
            return _py2bin_seen_frame(_py2bin_owner, _py2bin_code_of(_py2bin_owner))
        if _py2bin_asks == "origin" and _py2bin_prefix == "cr_":
            return None
        if _py2bin_asks == _py2bin_waits:
            if _py2bin_at > 0:
                return vars(_py2bin_owner).get("{WAITS}")
            return None
    if _py2bin_wanted == "__await__" and _py2bin_prefix == "gi_":
        # A generator marked with `types.coroutine` may be awaited.
        if getattr(type(_py2bin_owner), "_py2bin_maker", None) is not None:
            if _py2bin_code_of(_py2bin_owner).co_flags & 256:
                return lambda: _py2bin_owner
    raise AttributeError(
        "'" + _py2bin_called + "' object has no attribute '" + _py2bin_wanted + "'"
    )
"""


def _base_text(kind: str) -> str:
    """The class every machine of this kind is made from."""

    name, _called, prefix, of_type, waits = _BASES[kind]
    return f"""
class {name}:

    def __getattr__(self, _py2bin_wanted):
        return _py2bin_asked(self, _py2bin_wanted, {kind!r}, {prefix!r}, {waits!r})

    @property
    def __class__(self):
        import types as _py2bin_types

        return _py2bin_types.{of_type}

    def __repr__(self):
        return (
            "<{kind} object " + self._py2bin_named[1] + " at " + hex(id(self)) + ">"
        )

    def __reduce_ex__(self, _py2bin_protocol):
        raise TypeError("cannot pickle '{kind}' object")
"""


#: The name of the sentinel that tells an async generator's own yields from
#: the ones an `await` inside it produces. Both come out of the same state
#: machine as a plain `yield`, and the two go to different places: one to
#: whoever is iterating, the other to the event loop.
_AGEN_MARK = "_py2bin_agen_mark"

#: The awaitable `__anext__` answers with. It drives the machine, passes
#: anything untagged out to the loop, and answers with the payload of the
#: first tagged value it sees - which is `await`'s value, delivered the way
#: `__await__` delivers one: by returning it.
_AGEN_HELPER = f"""
{_AGEN_MARK} = object()


def _py2bin_hook(_py2bin_owner):
    if _py2bin_owner._py2bin_hooked is None:
        import sys as _py2bin_sys

        _py2bin_first, _py2bin_last = _py2bin_sys.get_asyncgen_hooks()
        _py2bin_owner._py2bin_hooked = _py2bin_last or False
        if _py2bin_first is not None:
            _py2bin_first(_py2bin_owner)


class _py2bin_stepper:

    def _py2bin_inner(self):
        if self.inner is None:
            self.inner = self.__await__()
        return self.inner

    def send(self, _py2bin_value):
        return self._py2bin_inner().send(_py2bin_value)

    def throw(self, _py2bin_exc, _py2bin_value=None, _py2bin_tb=None):
        return self._py2bin_inner().throw(_py2bin_exc, _py2bin_value, _py2bin_tb)

    def close(self):
        return self._py2bin_inner().close()


class _py2bin_astep(_py2bin_stepper):

    def __init__(self, _py2bin_owner, _py2bin_first=None):
        self.owner = _py2bin_owner
        self.first = _py2bin_first
        self.inner = None
        _py2bin_hook(_py2bin_owner)

    def __await__(self):
        _py2bin_sent = self.first
        _py2bin_wrong = None
        while True:
            try:
                if _py2bin_wrong is None:
                    _py2bin_item = self.owner.send(_py2bin_sent)
                else:
                    _py2bin_item = self.owner.throw(_py2bin_wrong)
            except StopIteration:
                raise StopAsyncIteration
            if type(_py2bin_item) is tuple:
                if len(_py2bin_item) == 2:
                    if _py2bin_item[0] is {_AGEN_MARK}:
                        return _py2bin_item[1]
            _py2bin_wrong = None
            _py2bin_sent = None
            try:
                _py2bin_sent = yield _py2bin_item
            except BaseException as _py2bin_met:
                _py2bin_wrong = _py2bin_met


class _py2bin_athrow(_py2bin_stepper):

    def __init__(self, _py2bin_owner, _py2bin_exc):
        self.owner = _py2bin_owner
        self.exc = _py2bin_exc
        self.inner = None

    def __await__(self):
        _py2bin_sent = None
        _py2bin_wrong = self.exc
        while True:
            try:
                if _py2bin_wrong is None:
                    _py2bin_item = self.owner.send(_py2bin_sent)
                else:
                    _py2bin_item = self.owner.throw(_py2bin_wrong)
            except StopIteration:
                raise StopAsyncIteration
            if type(_py2bin_item) is tuple:
                if len(_py2bin_item) == 2:
                    if _py2bin_item[0] is {_AGEN_MARK}:
                        return _py2bin_item[1]
            _py2bin_wrong = None
            _py2bin_sent = None
            try:
                _py2bin_sent = yield _py2bin_item
            except BaseException as _py2bin_met:
                _py2bin_wrong = _py2bin_met


class _py2bin_aclose(_py2bin_stepper):

    def __init__(self, _py2bin_owner):
        self.owner = _py2bin_owner
        self.inner = None

    def __await__(self):
        if self.owner.{STATE} == -1:
            return None
        try:
            yield from _py2bin_athrow(self.owner, GeneratorExit()).__await__()
        except (GeneratorExit, StopAsyncIteration):
            return None
        raise RuntimeError("async generator ignored GeneratorExit")
"""


class _TagYields(ast.NodeTransformer):
    """Mark this function's own `yield`s, leaving `await` alone.

    Run before the delegation pass turns every `await` into a `yield`, so
    what it marks is exactly what the program wrote.
    """

    def visit_Yield(self, node: ast.Yield) -> ast.AST:
        self.generic_visit(node)
        # Marked, and worked out before it is handed over.
        payload = node.value if node.value is not None else ast.Constant(value=None)
        return ast.copy_location(
            ast.Yield(
                value=ast.Tuple(
                    elts=[ast.Name(id=_AGEN_MARK, ctx=ast.Load()), payload],
                    ctx=ast.Load(),
                )
            ),
            node,
        )

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


#: What a generator's own `self` parameter is renamed to, so that it cannot be
#: confused with the machine's receiver of the same spelling.
_RECEIVER = "_py2bin_recv"


def _mentions_as_its_own(node: ast.AST, name: str) -> bool:
    """Whether a function's body uses `name` as a name of its own scope.

    Its own, or one it reads from outside: either way the name in this
    function's text means one thing. A function, lambda or class written
    inside it that binds the name as a parameter means another, and what
    is inside that one is not looked at - a generator at module level
    holding a class whose methods take `self` mentions no `self` at all.
    """

    def binds(inner: ast.AST) -> bool:
        arguments = getattr(inner, "args", None)
        return isinstance(arguments, ast.arguments) and name in _every_parameter(
            arguments
        )

    waiting: "list[ast.AST]" = list(ast.iter_child_nodes(node))
    while waiting:
        inner = waiting.pop()
        if isinstance(inner, ast.Name) and inner.id == name:
            return True
        if isinstance(
            inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
        ) and binds(inner):
            continue
        if isinstance(inner, ast.ClassDef):
            # A class body is a scope whose names are not its methods', and
            # a method reading `self` free is reading its own parameter in
            # every program that was meant to run.
            continue
        waiting.extend(ast.iter_child_nodes(inner))
    return False


class _Renamed(ast.NodeTransformer):
    """Rename one plain name throughout a function, parameters included."""

    def __init__(self, was: str, now: str) -> None:
        self.was = was
        self.now = now

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if node.id == self.was:
            return ast.copy_location(ast.Name(id=self.now, ctx=node.ctx), node)
        return node

    def visit_arg(self, node: ast.arg) -> ast.AST:
        if node.arg == self.was:
            return ast.copy_location(ast.arg(arg=self.now), node)
        return node


def _raise_thrown() -> list[ast.stmt]:
    """The top of a resume block."""

    return ast.parse(
        f"if {THROWN} is not None:\n"
        f"    _py2bin_e = {THROWN}\n"
        f"    {THROWN} = None\n"
        f"    raise _py2bin_e\n"
    ).body


class _AsWritten(ast.Name):
    """A name read as the plain local it is, not as the machine's attribute."""


class _Builtin(_AsWritten):
    """A builtin the machine calls, whatever the program calls by its name."""

    _py2bin_builtin = True


def _builtin(name: str) -> ast.expr:
    return _Builtin(id=name, ctx=ast.Load())


def _keep_what_statements_bind(node: ast.AST) -> None:
    """Keep a `def`, a `class` and an `import` across a suspension.

    A generator's body is cut into blocks, and each run of it is a call of
    its own: a plain local set in one is gone in the next. So every name the
    body binds is kept on the object that runs it - every name bound by
    *assignment*, which is what was looked for. A `def` binds one as well,
    and so do `class` and `import`, without an assignment to find. `def
    helper(v): ...` followed by a loop that yields `helper(x)` raised
    `UnboundLocalError` on the second value, and a helper `async def` inside
    a coroutine did at its first `await`.

    Each such statement is followed by the assignment it implies, from the
    plain name it bound to the kept one.
    """


    def names_of(statement: ast.stmt) -> "list[str]":
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return [statement.name]
        if isinstance(statement, ast.Import):
            return [
                one.asname or one.name.split(".")[0] for one in statement.names
            ]
        if isinstance(statement, ast.ImportFrom):
            return [
                one.asname or one.name for one in statement.names if one.name != "*"
            ]
        return []

    def walk(body: "list[ast.stmt]") -> "list[ast.stmt]":
        rebuilt: "list[ast.stmt]" = []
        for statement in body:
            bound = names_of(statement)
            if not isinstance(
                statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                for field in _NESTED:
                    held = getattr(statement, field, None)
                    if isinstance(held, list) and held and isinstance(held[0], ast.stmt):
                        setattr(statement, field, walk(held))
                for handler in getattr(statement, "handlers", ()):
                    handler.body = walk(handler.body)
                for case in getattr(statement, "cases", ()):
                    case.body = walk(case.body)
            rebuilt.append(statement)
            for name in bound:
                rebuilt.append(
                    ast.copy_location(
                        ast.Assign(
                            targets=[ast.Name(id=name, ctx=ast.Store())],
                            value=_AsWritten(id=name, ctx=ast.Load()),
                        ),
                        statement,
                    )
                )
        return rebuilt

    node.body = walk(node.body)
    ast.fix_missing_locations(node)


def _frame_name(index: int) -> str:
    """What a closure calls the generator it was made in."""

    return f"_py2bin_frame{index}"


def _own_bindings(scope: ast.AST) -> "set[str]":
    """The names a function, lambda or class body binds as its own.

    Everything Python makes local to it: what it assigns, deletes, defines,
    imports, loops over, catches and takes from `with` - and not what a
    function, class or comprehension written inside it binds, which is
    theirs. A name it declares `nonlocal` or `global` is not its own.
    """

    bound: "set[str]" = set()
    released: "set[str]" = set()
    arguments = getattr(scope, "args", None)
    if isinstance(arguments, ast.arguments):
        bound.update(_every_parameter(arguments))
    body = scope.body if isinstance(scope.body, list) else [scope.body]
    waiting: "list[ast.AST]" = list(body)
    while waiting:
        inner = waiting.pop()
        if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(inner.name)
            # Its decorators and defaults are worked out in this scope, and
            # a walrus in one binds here.
            for outside in (
                *getattr(inner, "decorator_list", ()),
                *(inner.args.defaults if hasattr(inner, "args") else ()),
                *(
                    one for one in (
                        inner.args.kw_defaults if hasattr(inner, "args") else ()
                    )
                    if one is not None
                ),
            ):
                waiting.append(outside)
            continue
        if isinstance(inner, ast.Lambda):
            continue
        if isinstance(inner, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            # Its targets are its own; a walrus inside it binds here.
            for below in ast.walk(inner):
                if isinstance(below, ast.NamedExpr) and isinstance(
                    below.target, ast.Name
                ):
                    bound.add(below.target.id)
            continue
        if isinstance(inner, ast.Name) and isinstance(inner.ctx, (ast.Store, ast.Del)):
            bound.add(inner.id)
        elif isinstance(inner, (ast.Import, ast.ImportFrom)):
            for one in inner.names:
                if one.name != "*":
                    bound.add(one.asname or one.name.split(".")[0])
        elif isinstance(inner, ast.ExceptHandler) and inner.name:
            bound.add(inner.name)
        elif isinstance(inner, (ast.Global, ast.Nonlocal)):
            released.update(inner.names)
        elif isinstance(inner, (ast.MatchAs, ast.MatchStar)) and inner.name:
            bound.add(inner.name)
        elif isinstance(inner, ast.MatchMapping) and inner.rest:
            bound.add(inner.rest)
        waiting.extend(ast.iter_child_nodes(inner))
    return bound - released


class _ThroughTheFrame(ast.NodeTransformer):
    """Inside a closure, read a generator's names off the generator.

    `held` is what is still the generator's at the point being read: its
    names, less whatever a scope on the way in has bound for itself.
    """

    def __init__(self, held: "set[str]", frame: str) -> None:
        self.held = set(held)
        self.frame = frame
        self.reached = False

    def within(self, node: ast.AST, held: "set[str]") -> ast.AST:
        """Visit `node` with a different set of names still the generator's."""

        before = self.held
        self.held = held
        try:
            return self.visit(node)
        finally:
            self.held = before

    def body_of(self, scope: ast.AST) -> None:
        """Rewrite a function's or a lambda's body, which is a scope."""

        inside = self.held - _own_bindings(scope)
        if isinstance(scope.body, list):
            rebuilt: "list[ast.stmt]" = []
            for statement in scope.body:
                if isinstance(statement, ast.Nonlocal):
                    # What it named is reached through the generator now,
                    # and a `nonlocal` for a name that is no enclosing
                    # function's local is not Python.
                    kept = [one for one in statement.names if one not in self.held]
                    if not kept:
                        rebuilt.append(ast.copy_location(ast.Pass(), statement))
                        continue
                    statement.names = kept
                rebuilt.append(self.within(statement, inside))
            scope.body = rebuilt
        else:
            scope.body = self.within(scope.body, inside)

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if node.id not in self.held or isinstance(node, _AsWritten):
            return node
        self.reached = True
        return ast.copy_location(
            ast.Attribute(
                value=ast.Name(id=self.frame, ctx=ast.Load()),
                attr=_slot(node.id),
                ctx=node.ctx,
            ),
            node,
        )

    def _capture(self, node):
        """What a pattern binds is kept where the rest of the names are."""

        name = node.rest if isinstance(node, ast.MatchMapping) else node.name
        self.generic_visit(node)
        cell = getattr(node, "_py2bin_kept_on", None)
        if isinstance(cell, ast.AST):
            node._py2bin_kept_on = self.visit(cell)
            return node
        if name in self.held:
            self.reached = True
            node._py2bin_kept_on = (self.frame, _slot(name))
        return node

    visit_MatchAs = _capture
    visit_MatchStar = _capture
    visit_MatchMapping = _capture

    def visit_ExceptHandler(self, node):
        self.generic_visit(node)
        if node.name not in self.held:
            return node
        self.reached = True
        return _caught_on(node, self.frame)

    def _function(self, node):
        # Worked out where the function is made: this scope, these names.
        node.args.defaults = [self.visit(one) for one in node.args.defaults]
        node.args.kw_defaults = [
            None if one is None else self.visit(one) for one in node.args.kw_defaults
        ]
        if getattr(node, "decorator_list", None):
            node.decorator_list = [self.visit(one) for one in node.decorator_list]
        self.body_of(node)
        return node

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function
    visit_Lambda = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        node.bases = [self.visit(one) for one in node.bases]
        for keyword in node.keywords:
            keyword.value = self.visit(keyword.value)
        node.decorator_list = [self.visit(one) for one in node.decorator_list]
        # A class body's names are the class body's and nobody else's: its
        # methods do not see them, so they read the generator's still.
        own = _own_bindings(node)
        rebuilt: "list[ast.stmt]" = []
        for statement in node.body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                rebuilt.append(self.visit(statement))
            else:
                rebuilt.append(self.within(statement, self.held - own))
        node.body = rebuilt
        return node

    def _comprehension(self, node):
        targets = {
            name.id
            for clause in node.generators
            for name in ast.walk(clause.target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        inside = self.held - targets
        first = node.generators[0]
        # The first iterable is worked out outside the comprehension.
        first.iter = self.visit(first.iter)
        for index, clause in enumerate(node.generators):
            if index:
                clause.iter = self.within(clause.iter, inside)
            clause.ifs = [self.within(test, inside) for test in clause.ifs]
        for field in ("elt", "key", "value"):
            if hasattr(node, field):
                setattr(node, field, self.within(getattr(node, field), inside))
        return node

    visit_ListComp = _comprehension
    visit_SetComp = _comprehension
    visit_DictComp = _comprehension
    visit_GeneratorExp = _comprehension


def _reach_through_the_frame(node: ast.AST, held: "set[str]", frame: str) -> bool:
    """Let a closure written in a generator read the generator's names.

    They are cut out of the body and kept as attributes of the object that
    runs it, so a `lambda` compiled in place looked for a plain local that
    is not there - and was refused, every time, with advice to pass the
    value in. That is not what Python does either: a closure reads the
    variable when it is *called*, and sees what the body has done to it
    since.

    The object that runs the body is what holds the variables, so a closure
    is given that object and reads them off it: `lambda r: self.rank[r]` in
    a method that yields, a helper `async def` inside a coroutine, a
    function that calls itself, `nonlocal total` and a write. Late, as
    Python reads them, and through a name of this generator's own - not a
    parameter, so the closure's signature is the one that was written.

    Answers whether anything was reached, which is whether the name has to
    be bound.
    """

    reacher = _ThroughTheFrame(held, frame)

    def closures(scope: ast.AST) -> None:
        """Each closure made in this body, and each method of a class in it."""

        waiting = list(ast.iter_child_nodes(scope))
        while waiting:
            inner = waiting.pop()
            if isinstance(inner, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
                # Its body only: a default and a decorator are this body's
                # own text, and the pass that keeps this body's names does
                # those.
                reacher.body_of(inner)
                for outside in (
                    *inner.args.defaults,
                    *(one for one in inner.args.kw_defaults if one is not None),
                    *getattr(inner, "decorator_list", ()),
                ):
                    waiting.append(outside)
                continue
            waiting.extend(ast.iter_child_nodes(inner))

    closures(node)
    if reacher.reached:
        ast.fix_missing_locations(node)
    return reacher.reached


def _refuse_closures_over_locals(node: ast.AST, held: set[str]) -> None:
    """A closure written in a generator cannot reach the generator's names.

    They are cut out of it and kept as attributes of the object that runs it,
    so a `lambda` compiled in place looks for a plain local that is not there.
    What came out was a `NameError` at the moment the closure was called,
    naming a variable written plainly two lines above it - and for a
    comprehension, a `SystemError` about a function returning NULL without an
    exception, which says nothing to anybody.

    A closure reaching *outwards*, past the generator to a name in the scope
    around it, is untouched: that name is a capture like any other.
    """

    for inner in ast.walk(node):
        if inner is node or not isinstance(
            inner, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        bound = {
            argument.arg
            for arguments in [inner.args]
            for argument in (
                *arguments.posonlyargs,
                *arguments.args,
                *arguments.kwonlyargs,
                *([arguments.vararg] if arguments.vararg else []),
                *([arguments.kwarg] if arguments.kwarg else []),
            )
        }
        body = inner.body if isinstance(inner.body, list) else [inner.body]
        for statement in body:
            for name in ast.walk(statement):
                if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
                    bound.add(name.id)
        # Its own name is the plain local its `def` bound, in the same call
        # that made it - a function that calls itself finds itself.
        bound.add(getattr(inner, "name", ""))
        wanted = sorted(
            {
                name.id
                for statement in body
                for name in ast.walk(statement)
                if isinstance(name, ast.Name)
                and not isinstance(name, _AsWritten)
                and isinstance(name.ctx, ast.Load)
                and name.id in held
                and name.id not in bound
            }
        )
        if wanted:
            raise GeneratorRewriteError(
                inner,
                f"this closure reads {', '.join(wanted)}, which belongs to the "
                f"generator around it - a generator's names are kept on the "
                f"object that runs it, so the closure would look for a local "
                f"that is not there. Pass it in, as a default or an argument",
            )


def _kept(entry: int) -> str:
    """Where the exception a clause caught is kept while the clause runs."""

    return f"_py2bin_kept{entry}"


def _before(entry: int) -> str:
    """Where what was being handled before a clause began is kept."""

    return f"_py2bin_before{entry}"


def _edges(kind: str) -> list[ast.stmt]:
    """The two states with no block of their own: not started, and finished.

    The dispatch below is a chain of `if self.<state> == N`, one arm per
    block, and there is no arm for either end. Before this, arriving at
    either fell off the bottom of the chain and went round the `while True`
    again, which is a program that stops answering - `next` on a generator
    already exhausted did it, and that is not an unusual thing to write.

    Both ends are also where `throw` lands when it is given a generator that
    has nothing suspended to raise *at*. Python does not run the body in
    that case: there is no `yield` waiting, so the exception simply comes
    back out of `throw`, and the generator is finished afterwards either
    way. `close` is `throw(GeneratorExit)`, so a generator closed before it
    ever ran gets its GeneratorExit straight back here without its body
    running - which is what Python does, and why closing one twice is quiet
    rather than a complaint that it ignored the exit.
    """

    return ast.parse(
        f"{_WHERE} = self.{STATE}\n"
        f"if {_WHERE} <= 0:\n"
        f"    if {_WHERE} == {RUNNING}:\n"
        f"        raise ValueError('{_BASES[kind][1]} already executing')\n"
        f"    if {THROWN} is not None:\n"
        f"        self.{STATE} = -1\n"
        f"        raise {THROWN}\n"
        f"    if {_WHERE} == -1:\n"
        + (
            "        raise RuntimeError('cannot reuse already awaited coroutine')\n"
            if kind == "coroutine"
            else "        raise StopIteration\n"
        )
        + f"self.{STATE} = {RUNNING}\n"
    ).body


def _every_parameter(arguments: ast.arguments) -> list[str]:
    """Every name the signature binds, in the order the maker hands them over.

    `*rest` and `**more` need nothing special: by the time the maker runs
    they are an ordinary tuple and dict in ordinary locals, and the machine
    stores them like any other parameter. Refusing them refused `async def
    __aexit__(self, *exc)`, which is how that method is written.
    """

    names = [
        argument.arg
        for argument in (
            *arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs
        )
    ]
    if arguments.vararg:
        names.append(arguments.vararg.arg)
    if arguments.kwarg:
        names.append(arguments.kwarg.arg)
    return names


def _incoming(position: int) -> str:
    """What the machine calls the argument in that position.

    Its own, not the function's: the two meet in `__init__`, and a method's
    first parameter is spelled the same as the receiver. The value still
    lands on the attribute the function's name, so the body reads what it
    always did.
    """

    return f"_py2bin_in{position}"


def _arguments(names: list[str]) -> ast.arguments:
    return ast.arguments(
        posonlyargs=[],
        args=[ast.arg(arg=name) for name in names],
        vararg=None,
        kwonlyargs=[],
        kw_defaults=[],
        kwarg=None,
        defaults=[],
    )


def _awaits(node: ast.AST) -> bool:
    """Whether this expression awaits, not counting a nested function.

    The node itself counts: `x and await f()` has the `await` *as* the second
    value rather than inside it, and looking only at children missed exactly
    the shape this is asked about.
    """

    if isinstance(node, ast.Await):
        return True
    for child in ast.iter_child_nodes(node):
        if isinstance(
            child,
            (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef),
        ):
            continue
        if isinstance(child, ast.Await) or _awaits(child):
            return True
    return False


def _is_async_comprehension(node: ast.AST) -> bool:
    """A comprehension the state machine cannot leave as one expression.

    Either it iterates something asynchronously, or it awaits somewhere
    inside - `[await one(i) for i in xs]` is as much a suspension point as
    `[x async for x in xs]`, and the machine cuts at statements, so both have
    to be written out as statements.
    """

    if not isinstance(
        node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    ):
        return False
    return any(clause.is_async for clause in node.generators) or _awaits(node)


class _Unfold(ast.NodeTransformer):
    """Turn `[x async for x in g()]` into the loop it is short for.

    An async comprehension is refused everywhere below this: the rewriter that
    turns an `async def` into a state machine will not hoist an `await` out of
    a comprehension, because a comprehension is one expression and the machine
    cuts at statements. So it is written out as statements first - a container,
    an `async for` filling it, and the name in place of the expression - and
    from there it is `async for`, which is already handled.

    The statements go immediately before the one that held it, so a
    comprehension inside a loop builds a new container each time round.
    """

    def __init__(self) -> None:
        self.made: list[ast.stmt] = []
        self.count = 0

    def visit_Lambda(self, node):
        return node

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit(self, node):
        if _is_async_comprehension(node):
            return self._unfold(node)
        return super().visit(node)

    def _unfold(self, node):
        # Inner comprehensions first, so one nested in another is a name by
        # the time this one is written out.
        node = super().generic_visit(node)
        self.count += 1
        name = f"_py2bin_ac{self.count}"
        if isinstance(node, ast.DictComp):
            empty: ast.expr = ast.Dict(keys=[], values=[])
        elif isinstance(node, ast.SetComp):
            empty = ast.Call(
                func=ast.Name(id="set", ctx=ast.Load()), args=[], keywords=[]
            )
        else:
            empty = ast.List(elts=[], ctx=ast.Load())
        if isinstance(node, ast.DictComp):
            step: ast.stmt = ast.Assign(
                targets=[
                    ast.Subscript(
                        value=ast.Name(id=name, ctx=ast.Load()),
                        slice=node.key,
                        ctx=ast.Store(),
                    )
                ],
                value=node.value,
            )
        else:
            step = ast.Expr(
                value=ast.Call(
                    func=ast.Attribute(
                        value=ast.Name(id=name, ctx=ast.Load()),
                        attr="add" if isinstance(node, ast.SetComp) else "append",
                        ctx=ast.Load(),
                    ),
                    args=[node.elt],
                    keywords=[],
                )
            )
        body = [step]
        for clause in reversed(node.generators):
            for condition in reversed(clause.ifs):
                body = [ast.If(test=condition, body=body, orelse=[])]
            loop = ast.AsyncFor if clause.is_async else ast.For
            body = [
                loop(
                    target=clause.target,
                    iter=clause.iter,
                    body=body,
                    orelse=[],
                    type_comment=None,
                )
            ]
        self.made.append(
            ast.Assign(targets=[ast.Name(id=name, ctx=ast.Store())], value=empty)
        )
        self.made.extend(body)
        return ast.Name(id=name, ctx=ast.Load())


class _UnfoldChoices(ast.NodeTransformer):
    """`c and await g()` and `await g() if c else 1`, written as statements.

    An `await` in one of these runs only when the program reaches it, and
    lifting it out in front - which is how every other `await` becomes a
    suspension point the machine can cut at - would run it whether or not the
    program said to. They were refused for that, and the refusal was right
    about the lifting and wrong about the construct: an `and` is an `if`, and
    a conditional expression is an `if` with two arms, so both can be written
    as the statements they stand for and the awaits inside become ordinary
    ones.
    """

    def __init__(self) -> None:
        self.made: list[ast.stmt] = []
        self.count = 0

    def _name(self) -> str:
        self.count += 1
        return f"_py2bin_pick{self.count}"

    def visit_Lambda(self, node):
        return node

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        self.generic_visit(node)
        if not any(_awaits(value) for value in node.values[1:]):
            return node
        held = self._name()
        # `a and b and c` is `t = a; if t: t = b; if t: t = c`, nested so that
        # each one is reached only when the one before it allowed it - which
        # is what the operator means and what the refusal was protecting.
        statements: list[ast.stmt] = [
            ast.Assign(
                targets=[ast.Name(id=held, ctx=ast.Store())], value=node.values[0]
            )
        ]
        innermost = statements
        for value in node.values[1:]:
            test: ast.expr = ast.Name(id=held, ctx=ast.Load())
            if isinstance(node.op, ast.Or):
                test = ast.UnaryOp(op=ast.Not(), operand=test)
            branch = ast.If(
                test=test,
                body=[
                    ast.Assign(
                        targets=[ast.Name(id=held, ctx=ast.Store())], value=value
                    )
                ],
                orelse=[],
            )
            innermost.append(branch)
            innermost = branch.body
        self.made.extend(statements)
        return ast.copy_location(ast.Name(id=held, ctx=ast.Load()), node)

    def visit_IfExp(self, node: ast.IfExp) -> ast.AST:
        self.generic_visit(node)
        if not (_awaits(node.body) or _awaits(node.orelse)):
            return node
        held = self._name()
        self.made.append(
            ast.If(
                test=node.test,
                body=[
                    ast.Assign(
                        targets=[ast.Name(id=held, ctx=ast.Store())],
                        value=node.body,
                    )
                ],
                orelse=[
                    ast.Assign(
                        targets=[ast.Name(id=held, ctx=ast.Store())],
                        value=node.orelse,
                    )
                ],
            )
        )
        return ast.copy_location(ast.Name(id=held, ctx=ast.Load()), node)


def _refuse_capturing_the_target(node: ast.GeneratorExp) -> None:
    """A closure written inside a genexp cannot capture what the genexp binds.

    Python closes over the variable, so every such closure sees the last
    value the genexp produced - `list((lambda: i) for i in range(3))` is
    `[2, 2, 2]`. A genexp here becomes a generator function and its names
    become attributes of the object that runs it, so the closure looked for
    `i` where there is none and the call raised `NameError` naming a variable
    the program had plainly written.

    Refused where the list, set and dict forms are already refused, and for
    the same reason: capturing by value would answer `[0, 1, 2]`, and a
    disagreement is worth saying rather than arriving at.
    """

    bound = {
        name.id
        for clause in node.generators
        for name in ast.walk(clause.target)
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
    }
    for inner in ast.walk(node):
        if not isinstance(inner, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        read = {
            name.id
            for name in ast.walk(inner)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Load)
        }
        caught = sorted(read & bound)
        if caught:
            spelled = ", ".join(caught)
            raise GeneratorRewriteError(
                inner,
                f"this closure captures {spelled} from the generator "
                f"expression around it, which rebinds it on every turn - "
                f"captures are taken by value here, so every closure would "
                f"see a different value where Python gives them all the last "
                f"one. Write it as a default (`lambda {caught[0]}="
                f"{caught[0]}: ...`) to say the by-value thing",
            )


#: The cell a genexp makes for a variable of its own that one inside reads.
_GENEXP_CELL = "_py2bin_gecell"


class _Genexps(ast.NodeTransformer):
    """`(elt for x in it)` written as the generator function it is.

    It was gathered into a list and an iterator handed back over that, which
    is right for the values and wrong for when they are computed: the whole
    sequence ran before anything asked for the first item. Side effects
    happened too early, a large sequence was built in full, and an endless one
    - `(x * 2 for x in count())` - never came back at all.

    CPython makes a genexp a function, and so does this. The first iterable
    is evaluated where the expression is written, as it is there, and passed
    in; everything else waits to be asked for.
    """

    def __init__(self) -> None:
        self.made: list[ast.stmt] = []
        self.count = 0
        self.cells = 0
        # The names of the generator this statement is in, if it is in one.
        self.held: set[str] = set()

    def visit_Lambda(self, node):
        return node

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def shared_with_inner(self, node: ast.GeneratorExp) -> list[str]:
        """Give what this genexp binds a cell where a genexp inside reads it.

        `tuple(tuple(v * p[0] for v in p) for p in rows)`: the inner one
        reads the outer one's `p`, and reads it when it is asked for a value.
        Each becomes a function of its own, written side by side, so the
        inner one looked for `p` where there is none - `NameError`, at run
        time, for a name plainly in scope. The variable becomes a cell the
        outer one makes and hands to the inner one, which is what Python
        gives them: one variable, read late.
        """

        first = node.generators[0].iter
        own = {
            name.id
            for clause in node.generators
            for name in ast.walk(clause.target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        parts: list[ast.AST] = [node.elt]
        for clause in node.generators:
            parts.extend(clause.ifs)
            if clause.iter is not first:
                parts.append(clause.iter)
        caught: set[str] = set()
        rebound: set[str] = set()
        for part in parts:
            for inner in ast.walk(part):
                if isinstance(inner, ast.comprehension):
                    rebound |= {
                        name.id
                        for name in ast.walk(inner.target)
                        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
                    }
                if not isinstance(inner, ast.GeneratorExp):
                    continue
                outside = inner.generators[0].iter
                skipped = {id(below) for below in ast.walk(outside)}
                its_own = {
                    name.id
                    for below in ast.walk(inner)
                    if isinstance(below, ast.comprehension)
                    for name in ast.walk(below.target)
                    if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
                }
                caught |= {
                    name.id
                    for name in ast.walk(inner)
                    if isinstance(name, ast.Name)
                    and isinstance(name.ctx, ast.Load)
                    and id(name) not in skipped
                    and name.id in own
                    and name.id not in its_own
                }
        cells: list[str] = []
        for name in sorted(caught):
            if name in rebound:
                raise GeneratorRewriteError(
                    node,
                    f"a generator expression inside this one reads {name}, "
                    f"and a comprehension inside it binds a {name} of its "
                    f"own - which of the two each mention means is not "
                    f"followed here yet",
                )
            self.cells += 1
            cell = f"{_GENEXP_CELL}{self.cells}_{name}"
            cells.append(cell)
            for clause in node.generators:
                clause.target = _Named(name, cell).visit(clause.target)
                if clause.iter is not first:
                    clause.iter = _Named(name, cell).visit(clause.iter)
                clause.ifs = [_Named(name, cell).visit(test) for test in clause.ifs]
            node.elt = _Named(name, cell).visit(node.elt)
        return cells

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> ast.AST:
        if any(clause.is_async for clause in node.generators):
            # An async one is a different animal and is unfolded elsewhere.
            self.generic_visit(node)
            _refuse_capturing_the_target(node)
            return node
        _refuse_capturing_the_target(node)
        made_here = self.shared_with_inner(node)
        # Inner ones first, so a genexp inside another is already a call.
        self.generic_visit(node)
        self.count += 1
        name = f"_py2bin_ge{self.count}"
        source = "_py2bin_ge_src"
        # A cell an enclosing genexp made, read in here: handed in beside the
        # iterable, since this function is written out beside that one and
        # not inside it.
        first_iterable = {id(below) for below in ast.walk(node.generators[0].iter)}
        handed = sorted(
            {
                inner.id
                for inner in ast.walk(node)
                if isinstance(inner, ast.Name)
                and inner.id.startswith(_GENEXP_CELL)
                and id(inner) not in first_iterable
            }
            - set(made_here)
        )
        # And what it reads of a generator it is written in. That one's
        # names are kept on the object that runs it, so a function written
        # in its body finds none of them - this was refused, as every
        # closure there is. A genexp need not be: what it reads is handed in
        # beside the iterable. By value, which is right, because a name
        # whose value could still change by the time it is read has been
        # given a cell before this, and the cell is what is handed in.
        if self.held:
            its_own = {
                name.id
                for below in ast.walk(node)
                if isinstance(below, ast.comprehension)
                for name in ast.walk(below.target)
                if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
            }
            handed += sorted(
                {
                    inner.id
                    for inner in ast.walk(node)
                    if isinstance(inner, ast.Name)
                    and isinstance(inner.ctx, ast.Load)
                    and id(inner) not in first_iterable
                    and inner.id in self.held
                    and inner.id not in its_own
                }
                - set(handed)
            )
        body: list[ast.stmt] = [ast.Expr(value=ast.Yield(value=node.elt))]
        for index, clause in enumerate(reversed(node.generators)):
            for condition in reversed(clause.ifs):
                body = [ast.If(test=condition, body=body, orelse=[])]
            first = index == len(node.generators) - 1
            body = [
                ast.For(
                    target=clause.target,
                    iter=(
                        ast.Name(id=source, ctx=ast.Load())
                        if first
                        else clause.iter
                    ),
                    body=body,
                    orelse=[],
                    type_comment=None,
                )
            ]
        body = [
            ast.Assign(
                targets=[ast.Name(id=cell, ctx=ast.Store())],
                value=ast.List(elts=[ast.Constant(value=None)], ctx=ast.Load()),
            )
            for cell in made_here
        ] + body
        self.made.append(
            ast.FunctionDef(
                name=name,
                args=_arguments([source, *handed]),
                body=body,
                decorator_list=[],
                type_params=[],
                returns=None,
            )
        )
        return ast.copy_location(
            ast.Call(
                func=ast.Name(id=name, ctx=ast.Load()),
                args=[
                    node.generators[0].iter,
                    *(ast.Name(id=cell, ctx=ast.Load()) for cell in handed),
                ],
                keywords=[],
            ),
            node,
        )


def expand_genexps(
    body: list[ast.stmt], names: "set[str] | None" = None
) -> list[ast.stmt]:
    """Write out every generator expression in these statements.

    `names` is what the generator these statements are in binds, when they
    are in one: a genexp there is handed what it reads of them.
    """

    rebuilt: list[ast.stmt] = []
    for statement in body:
        inside = names
        if isinstance(statement, ast.AsyncFunctionDef) or (
            isinstance(statement, ast.FunctionDef) and is_generator(statement)
        ):
            inside = _bound_here(statement)
        elif isinstance(statement, (ast.FunctionDef, ast.ClassDef)):
            inside = None
        for field in _NESTED:
            held = getattr(statement, field, None)
            if isinstance(held, list) and held and isinstance(held[0], ast.stmt):
                setattr(statement, field, expand_genexps(held, inside))
        for handler in getattr(statement, "handlers", ()):
            handler.body = expand_genexps(handler.body, inside)
        maker = _Genexps()
        maker.held = set(names or ())
        statement = maker.visit(statement)
        if maker.made:
            for made in maker.made:
                # Where the expression it came from was written. Without a
                # line of its own it was given line one, and the check that
                # refuses a capture whose value is still moving then saw
                # every name in the scope as bound *after* it - so
                # `list(f(v) for v in xs)`, with `f` defined just above, was
                # refused for a disagreement that was not there.
                ast.copy_location(made, statement)
                ast.fix_missing_locations(made)
            rebuilt.extend(maker.made)
        rebuilt.append(statement)
    return rebuilt


def unfold_conditional_awaits(body: list[ast.stmt]) -> list[ast.stmt]:
    """Write out every `and`, `or` and `a if c else b` that awaits.

    The statements go in front of the one that held the expression, which is
    where they run - except for a `while`, whose test runs again every turn
    and where putting them in front would run them once. That one is left to
    the refusal it already had.
    """

    rebuilt: list[ast.stmt] = []
    for statement in body:
        for field in _NESTED:
            held = getattr(statement, field, None)
            if isinstance(held, list) and held and isinstance(held[0], ast.stmt):
                setattr(statement, field, unfold_conditional_awaits(held))
        for handler in getattr(statement, "handlers", ()):
            handler.body = unfold_conditional_awaits(handler.body)
        if isinstance(statement, ast.While):
            if _awaits(statement.test):
                # A `while` test runs again every turn, so the statements it
                # unfolds to have to run every turn too - which means inside
                # the loop rather than in front of it. `while c:` becomes
                # `while True:` with the test taken at the top and a `break`
                # when it says no. An `else` runs when the test is what ended
                # it, so it goes in front of that `break` and not on the path
                # a `break` in the body takes - which is what `else` means.
                ending: list[ast.stmt] = list(statement.orelse)
                ending.append(ast.Break())
                statement = ast.copy_location(
                    ast.While(
                        test=ast.Constant(value=True),
                        body=[
                            ast.If(
                                test=ast.UnaryOp(
                                    op=ast.Not(), operand=statement.test
                                ),
                                body=ending,
                                orelse=[],
                            ),
                            *statement.body,
                        ],
                        orelse=[],
                    ),
                    statement,
                )
                ast.fix_missing_locations(statement)
                # Its own body is unfolded now that the test lives in it.
                statement.body = unfold_conditional_awaits(statement.body)
            rebuilt.append(statement)
            continue
        unfolder = _UnfoldChoices()
        if any(_is_async_comprehension(inner) for inner in ast.walk(statement)):
            statement = unfolder.visit(statement)
        if unfolder.made:
            for made in unfolder.made:
                ast.fix_missing_locations(made)
            rebuilt.extend(unfolder.made)
        rebuilt.append(statement)
    return rebuilt


def unfold_async_comprehensions(body: list[ast.stmt]) -> list[ast.stmt]:
    """Write out every async comprehension in these statements, in place."""

    rebuilt: list[ast.stmt] = []
    for statement in body:
        for field in _NESTED:
            held = getattr(statement, field, None)
            if isinstance(held, list) and held and isinstance(held[0], ast.stmt):
                setattr(statement, field, unfold_async_comprehensions(held))
        for handler in getattr(statement, "handlers", ()):
            handler.body = unfold_async_comprehensions(handler.body)
        if any(_is_async_comprehension(inner) for inner in ast.walk(statement)):
            unfolder = _Unfold()
            statement = unfolder.visit(statement)
            for made in unfolder.made:
                ast.fix_missing_locations(made)
            rebuilt.extend(unfolder.made)
        rebuilt.append(statement)
    return rebuilt


def expand(tree: ast.Module) -> ast.Module:
    """Replace every generator function in `tree` with its class and maker.

    Applied to a whole module before anything is compiled, so the rest of the
    emitter never sees a `yield` - it sees a class, which it already knows how
    to compile, and a function that returns an instance of it.
    """

    tree.body = expand_genexps(tree.body)
    counter = 0
    wants_helper = False
    kinds: set[str] = set()

    def walk(
        body: list[ast.stmt],
        hoist: list[ast.stmt] | None = None,
        around: str = "",
    ) -> list[ast.stmt]:
        """Rewrite these statements; `hoist` takes the classes made on the way.

        A generator *method* becomes a machine class and a maker, and a class
        inside a class body is not something the emitter translates - so
        `def items(self): yield` and every `async def` method were refused,
        which is most of the ways either gets written. The machine has no
        business being in there anyway: it is not a member of the class, only
        something the method makes an instance of. It goes out in front of the
        class instead, where it is bound by the time any method can run.
        """

        nonlocal counter

        def marked(maker: ast.FunctionDef, made: ast.ClassDef, kind: str) -> None:
            """Note the kind, and let a decorated one find its maker.

            `types.coroutine` says what it has to say by changing the
            function's `__code__`, and its generators have to answer for it.
            """

            kinds.add(kind)
            if kind == "generator" and maker.decorator_list and hoist is None:
                maker.decorator_list.append(
                    ast.fix_missing_locations(
                        ast.copy_location(
                            ast.Call(
                                func=ast.Name(id="_py2bin_made_by", ctx=ast.Load()),
                                args=[ast.Name(id=made.name, ctx=ast.Load())],
                                keywords=[],
                            ),
                            maker,
                        )
                    )
                )

        rebuilt: list[ast.stmt] = []
        made_here = rebuilt if hoist is None else hoist
        for statement in body:
            if isinstance(statement, ast.AsyncFunctionDef):
                counter += 1
                # Every `async def` becomes the machine, whether or not it
                # awaits: what makes it a coroutine is being awaitable, not
                # being suspended.
                plain = ast.FunctionDef(
                    name=statement.name,
                    args=statement.args,
                    # An async comprehension is written out as the `async for`
                    # it is short for before the machine sees it, because the
                    # machine cuts at statements and a comprehension is one
                    # expression.
                    body=walk(
                        unfold_async_comprehensions(
                            unfold_conditional_awaits(statement.body)
                        ),
                        around=f"{around}{statement.name}.<locals>.",
                    ),
                    decorator_list=statement.decorator_list,
                    type_params=[],
                    # Kept, so the machine's maker can carry it: an `async
                    # def` reported every annotation but `return`.
                    returns=statement.returns,
                )
                ast.copy_location(plain, statement)
                # An `async def` that yields is an async generator, which is
                # a different thing from a coroutine: driven by `__aiter__`
                # and `__anext__` rather than awaited. Its own yields are
                # marked so that the step object can tell them from the ones
                # an `await` inside it makes - the machine turns both into
                # the same `yield`, and they go to different places.
                agen = is_generator(plain)
                if agen:
                    nonlocal wants_helper
                    wants_helper = True
                made, maker = rewrite(
                    plain, counter, awaitable=not agen, asynchronous=agen,
                    qualified=around + statement.name,
                )
                marked(maker, made, "async_generator" if agen else "coroutine")
                made_here.extend(
                    _called(made, "async_generator" if agen else "coroutine")
                )
                rebuilt.append(maker)
                continue
            if isinstance(statement, ast.FunctionDef) and is_generator(statement):
                counter += 1
                # Its own body first: a generator written inside a generator
                # has to become its machine before this one is cut into
                # blocks, or the blocks would hold a `def` that still yields.
                shown = (
                    "<genexpr>"
                    if statement.name.startswith("_py2bin_ge")
                    else statement.name
                )
                statement.body = walk(
                    statement.body, around=f"{around}{shown}.<locals>."
                )
                made, maker = rewrite(
                    statement, counter, qualified=around + shown,
                )
                marked(maker, made, "generator")
                made_here.extend(_called(made, "generator"))
                rebuilt.append(maker)
                continue
            if isinstance(statement, ast.ClassDef):
                lifted: list[ast.stmt] = []
                statement.body = walk(
                    statement.body, hoist=lifted, around=f"{around}{statement.name}."
                )
                # In front of the class, not inside it: the maker names the
                # machine when it *runs*, so the machine only has to exist by
                # then - but a class body is not somewhere one can be written.
                rebuilt.extend(lifted)
                rebuilt.append(statement)
                continue
            if isinstance(statement, ast.FunctionDef):
                statement.body = walk(
                    statement.body, around=f"{around}{statement.name}.<locals>."
                )
                rebuilt.append(statement)
                continue
            # Every other body a statement holds. Only `def` and `class` were
            # descended into, so a generator written inside an `if`, a `for`
            # or a `try` was never turned into its machine and reached the
            # emitter still yielding - `if True:` around a `def` was enough.
            for field in _NESTED:
                held = getattr(statement, field, None)
                if (
                    isinstance(held, list)
                    and held
                    and isinstance(held[0], ast.stmt)
                ):
                    setattr(statement, field, walk(held, hoist, around))
            for handler in getattr(statement, "handlers", ()):
                handler.body = walk(handler.body, hoist, around)
            for case in getattr(statement, "cases", ()):
                case.body = walk(case.body, hoist, around)
            rebuilt.append(statement)
        return rebuilt

    tree.body = walk(tree.body)
    if wants_helper:
        # In front of everything, because an `async def` at the top of the
        # file is rewritten into a class whose `__anext__` names it.
        helper = ast.parse(_AGEN_HELPER).body
        for statement in helper:
            ast.fix_missing_locations(statement)
        tree.body = walk(helper) + tree.body
    if kinds:
        shared = _SHARED_HELPER + "".join(_base_text(kind) for kind in sorted(kinds))
        tree.body = ast.parse(shared).body + tree.body
    return tree
