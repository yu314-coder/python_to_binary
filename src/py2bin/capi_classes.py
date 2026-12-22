"""`super()` and `__class__` in methods, for the C-API emitter.

Both mean the class whose body the method was written in, and CPython keeps
that class in a cell the method closes over. The emitter reads the class by
its name instead, which is the same thing for an ordinary class at the top of
a module and costs nothing - and is something else, or nothing, for a class
made in a function, one written in another class, one a decorator replaced
and one whose name was bound again. Those get the cell: a one-element list
made in front of the class and filled as soon as the class exists.
"""

from __future__ import annotations

import ast

#: The cells, one per class that needs one.
CELL = "_py2bin_class"

_HELPER = """
def _py2bin_in_cell(_py2bin_cell):
    def _py2bin_put(_py2bin_made):
        _py2bin_cell[0] = _py2bin_made
        return _py2bin_made
    return _py2bin_put


def _py2bin_made_again(_py2bin_cell, _py2bin_made):
    # A decorator that makes the class afresh - `dataclass(slots=True)` does,
    # to give it slots - points the methods it carried over at the new one.
    _py2bin_first = _py2bin_cell[0]
    if _py2bin_made is _py2bin_first or not isinstance(_py2bin_made, type):
        return
    if _py2bin_made.__qualname__ != _py2bin_first.__qualname__:
        return
    if _py2bin_first not in _py2bin_made.__mro__:
        _py2bin_cell[0] = _py2bin_made
"""

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = (*_FUNCTIONS, ast.Lambda, ast.ClassDef)


def _within(scope: ast.AST):
    """Every node of this scope, down to the scopes written in it."""

    waiting = list(ast.iter_child_nodes(scope))
    while waiting:
        node = waiting.pop()
        yield node
        if not isinstance(node, _SCOPES):
            waiting.extend(ast.iter_child_nodes(node))


def _bare_super(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
        and not node.args
        and not node.keywords
    )


def _placed(made: ast.AST, node: ast.AST) -> ast.AST:
    for inner in ast.walk(made):
        if isinstance(inner, (ast.expr, ast.stmt)):
            ast.copy_location(inner, node)
    return made


class _InMethod(ast.NodeTransformer):
    """Say in a method's text which class it means."""

    def __init__(self, cell: str, first: "str | None") -> None:
        self.cell = cell
        self.first = first
        self.nested = 0

    def _class(self, node: ast.AST) -> ast.expr:
        read = ast.Subscript(
            value=ast.Name(id=self.cell, ctx=ast.Load()),
            slice=ast.Constant(value=0),
            ctx=ast.Load(),
        )
        return ast.fix_missing_locations(ast.copy_location(read, node))

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if node.id == "__class__" and isinstance(node.ctx, ast.Load):
            return self._class(node)
        return node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        # A function inside a method has no first argument `super()` could
        # mean, and the emitter reports that as Python does.
        if _bare_super(node) and self.first is not None and not self.nested:
            node.args = [
                self._class(node),
                ast.copy_location(ast.Name(id=self.first, ctx=ast.Load()), node),
            ]
            return node
        return self.generic_visit(node)

    def _function(self, node):
        self.nested += 1
        self.generic_visit(node)
        self.nested -= 1
        return node

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function
    visit_Lambda = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        return node  # done already, and its methods mean that class


class _Classes(ast.NodeTransformer):
    def __init__(self, tree: ast.Module) -> None:
        self.count = 0
        self.functions = 0
        self.classes = 0
        self.loops = 0
        #: The cells to make in front of the outermost class being read.
        self.waiting: list[str] = []
        self.wants_helper = False
        seen: set[str] = set()
        #: What the module binds more than once, so that the name of a class
        #: may come to mean another.
        self.moves: set[str] = set()
        for node in _within(tree):
            name = (
                node.name
                if isinstance(node, (*_FUNCTIONS, ast.ClassDef))
                else node.id
                if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
                else None
            )
            if name is not None:
                (self.moves if name in seen else seen).add(name)

    def _function(self, node):
        outside, self.classes = self.classes, 0
        waiting, self.waiting = self.waiting, []
        self.functions += 1
        self.generic_visit(node)
        self.functions -= 1
        self.classes, self.waiting = outside, waiting
        return node

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function
    visit_Lambda = _function

    def _loop(self, node):
        self.loops += 1
        self.generic_visit(node)
        self.loops -= 1
        return node

    visit_For = _loop
    visit_While = _loop

    def _needs(self, node: ast.ClassDef, methods: list) -> bool:
        named = any(
            isinstance(inner, ast.Name) and inner.id == "__class__"
            for method in methods
            for inner in ast.walk(method)
        )
        if named:
            return True
        asking = [
            method for method in methods if any(map(_bare_super, _within(method)))
        ]
        return bool(asking) and (
            self.functions > 0
            or self.classes > 0
            or self.loops > 0
            or bool(node.decorator_list)
            or node.name in self.moves
            or any(
                isinstance(method, ast.AsyncFunctionDef)
                or any(
                    isinstance(inner, (ast.Yield, ast.YieldFrom))
                    for inner in _within(method)
                )
                for method in asking
            )
        )

    def visit_ClassDef(self, node: ast.ClassDef):
        self.classes += 1
        self.generic_visit(node)
        self.classes -= 1
        methods = [one for one in _within(node) if isinstance(one, _FUNCTIONS)]
        after: list[ast.stmt] = []
        if self._needs(node, methods):
            self.count += 1
            cell = f"{CELL}{self.count}"
            self.waiting.append(cell)
            for method in methods:
                arguments = (*method.args.posonlyargs, *method.args.args)
                reader = _InMethod(cell, arguments[0].arg if arguments else None)
                method.body = [reader.visit(one) for one in method.body]
            if node.decorator_list:
                self.wants_helper = True
                put = ast.parse(f"_py2bin_in_cell({cell})", mode="eval").body
                node.decorator_list.append(_placed(put, node))
                after = ast.parse(f"_py2bin_made_again({cell}, {node.name})").body
            else:
                after = ast.parse(f"{cell}[0] = {node.name}").body
        before: list[ast.stmt] = []
        if not self.classes and self.waiting:
            before = ast.parse(
                "\n".join(f"{cell} = [None]" for cell in self.waiting)
            ).body
            self.waiting = []
        if not before and not after:
            return node
        for made in (*before, *after):
            _placed(made, node)
        return [*before, node, *after]


def expand(tree: ast.Module) -> ast.Module:
    """Give the class to every method that asks for one its name cannot tell."""

    if not any(
        _bare_super(node) or isinstance(node, ast.Name) and node.id == "__class__"
        for node in ast.walk(tree)
    ):
        return tree
    if any(
        isinstance(node, ast.Name)
        and node.id == "super"
        and not isinstance(node.ctx, ast.Load)
        for node in ast.walk(tree)
    ):
        return tree  # the program's own `super`, whatever it is
    classes = _Classes(tree)
    tree = classes.visit(tree)
    if classes.wants_helper:
        tree.body = ast.parse(_HELPER).body + tree.body
    return tree
