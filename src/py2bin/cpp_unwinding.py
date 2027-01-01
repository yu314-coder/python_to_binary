"""What a container does when an element's own copy leaves by an exception.

The containers in the shipped headers build their elements where they stand,
and what builds one is `__py2bin_copy_into` and the three beside it: calls the
C stage turns into the copy of whatever class the element is. A name says
nothing of whether that copy can throw, so each is told apart here, where the
copies of the templates exist and the classes can be asked. One whose element
may throw is written under a name of its own, which the exception pass finds
as it finds any function that can throw, and tests the flag after.

And the headers say, in one spelling, what has to be put back:

    if (__py2bin_attempt) { step } else { what undoes it }

which is a `try` whose handler undoes and throws again where a step can
throw, and the step alone everywhere else - so a vector of numbers is the
code it always was, and a program with no handler, where an exception ends
the program before anything is taken apart, has none of this in it.
"""

from __future__ import annotations

import re

from . import cpp_parts

#: How the headers mark a step an element may leave by throwing.
ATTEMPT = "__py2bin_attempt"

_AN_ATTEMPT = re.compile(rf"\bif\s*\(\s*{ATTEMPT}\s*\)\s*\{{")

#: Each way the headers build an element, and what it is written as where
#: that may throw. The C stage knows both names for the same thing.
MAY_THROW = {
    "__py2bin_copy_into": "__py2bin_copy_or_throw",
    "__py2bin_move_into": "__py2bin_move_or_throw",
    "__py2bin_relocate_into": "__py2bin_relocate_or_throw",
    "__py2bin_default_into": "__py2bin_default_or_throw",
}

_BUILDS = re.compile(r"\b(" + "|".join(MAY_THROW) + r")\s*(?=\()")


#: A member of an object being built from a list, copied from its value.
_A_PART_COPIED = re.compile(
    rf"\b(__py2bin_copy_into)\s*\([^;]*\)\s*;\s*{cpp_parts.PART}\s*\([^;]*,\s*(\w+)\s*\)\s*;"
)


class _Reading:
    """Which classes' constructors may leave by an exception, and by which way."""

    def __init__(self, text: str, frontend) -> None:
        self.frontend = frontend
        code = frontend._without_literals(text)
        #: Each class: where its body is, and its constructors' bodies by
        #: what they build from - nothing, a copy, or what may be taken from.
        #: And what the elements of each container are.
        self.spans: "list[tuple[int, int, str]]" = []
        self.holds: "dict[str, str]" = {}
        self.written: "dict[str, dict[str, str]]" = {}
        for head in frontend._CLASS_HEAD.finditer(text):
            try:
                closes = frontend._matching(code, head.end() - 1)
            except ValueError:
                continue
            name = head.group(2)
            self.spans.append((head.end(), closes, name))
            self.written.setdefault(name, {})
            if name in frontend._VALUE_TYPES:
                self.holds[name] = frontend._VALUE_TYPES[name]
        self.spans.sort()
        for match, closing, name, _returns in frontend._every_body(text):
            owner = frontend._owner_of(text, match)
            if owner not in self.written:
                continue
            if name == frontend._COPIES_ITSELF:
                kind = "copy"
            elif name == owner:
                kind = self._kind(owner, match.group(2))
            else:
                continue
            if kind is not None:
                self.written[owner][kind] = (
                    self.written[owner].get(kind, "") + code[match.end() - 1: closing]
                )

    def _kind(self, owner: str, parameters: str) -> "str | None":
        parts = [one for one in self.frontend._split_arguments(parameters) if one.strip()]
        if not parts or all("=" in one for one in parts):
            return "default"
        own = re.fullmatch(
            rf"\s*(?:const\s+)?(?:struct\s+)?{re.escape(owner)}\s*&{{1,2}}\s*\w*\s*", parts[0]
        )
        if own is None:
            return None
        if len(parts) > 1 and re.search(
            rf"\bint\s+{self.frontend._MOVING}\w*\s*$", parts[1]
        ):
            return "move"
        return "copy" if len(parts) == 1 else None

    def raising(self, throwing: "set[str]") -> "dict[str, set[str]]":
        """For each class, which of its `copy`, `move` and `default` may throw."""

        called = re.compile(r"(?:(?<![\w>~])|(?<=->))([A-Za-z_]\w*)\s*\(")
        found: "dict[str, set[str]]" = {name: set() for name in self.written}

        def parts(name: str) -> "list[str]":
            return [held for _member, held in self.frontend._member_classes(name)] + list(
                self.frontend._BASES.get(name) or []
            )

        # An operator is used by its symbol. Read as possibly this class's
        # wherever the symbol is: that costs a test of a flag that is zero.
        symbols = [
            re.compile(rf"(?<![-+*/%&|^<>=!]){re.escape(one[8:])}(?![-+*/%&|^<>=])")
            for one in throwing
            if re.fullmatch(r"operator[^\w\s(\[]+", one)
        ]
        for name, bodies in self.written.items():
            for kind, body in bodies.items():
                if self.frontend._THROW.search(body) or any(
                    one.search(body) for one in symbols
                ) or any(
                    one.group(1) in throwing and one.group(1) != name
                    for one in called.finditer(body)
                ):
                    found[name].add(kind)
        while True:
            grown = False
            for name, bodies in self.written.items():
                for kind in ("copy", "move", "default"):
                    if kind in found[name]:
                        continue
                    asked = kind
                    if kind == "move" and "move" not in bodies and "copy" in bodies:
                        # Moved, a class with only a copy is copied.
                        if "copy" in found[name]:
                            found[name].add(kind)
                            grown = True
                        continue
                    if any(asked in found.get(one, ()) for one in parts(name)):
                        found[name].add(kind)
                        grown = True
            if not grown:
                return found

    def owner_at(self, at: int) -> "str | None":
        """The innermost class whose body holds `at`."""

        within = None
        for start, end, name in self.spans:
            if start > at:
                break
            if at < end:
                within = name
        return within

    def element_of(self, owner: "str | None") -> str:
        held = self.holds.get(owner or "", "")
        if "*" in held:
            return ""
        return re.sub(r"\b(?:const|volatile|struct|class)\b", " ", held).strip()


def settle_attempts(text: str, frontend, caught: bool) -> str:
    """Each attempt as a `try` or as the step alone, and what may throw named.

    `caught` says that something in the program could catch what is thrown.
    Fills `frontend._COPIES_THAT_THROW`, for the copies C++ writes itself.
    """

    frontend._COPIES_THAT_THROW.clear()
    if caught:
        text = _named_where_they_throw(text, frontend)
    if ATTEMPT not in text:
        return text
    code = frontend._without_literals(text)
    edits: "list[tuple[int, int, str]]" = []
    reading = None
    for found in _AN_ATTEMPT.finditer(code):
        step_ends = frontend._matching(code, found.end() - 1)
        other = re.compile(r"\s*else\s*\{").match(code, step_ends)
        undo_ends = frontend._matching(code, other.end() - 1)
        if reading is None:
            reading = [
                (start, end) for start, end, name in _class_spans(text, code, frontend)
                if name in frontend._HOLDS_WHAT_THROWS
            ]
        if any(start <= found.start() < end for start, end in reading):
            edits.append((found.start(), found.end(), "try {"))
            edits.append((step_ends, other.end(), " catch (...) {"))
            edits.append((undo_ends - 1, undo_ends, " throw; }"))
        else:
            edits.append((found.start(), found.end(), ""))
            edits.append((step_ends - 1, undo_ends, ""))
    for start, end, written in sorted(edits, reverse=True):
        text = text[:start] + written + text[end:]
    return text


def _class_spans(text: str, code: str, frontend) -> "list[tuple[int, int, str]]":
    spans = []
    for head in frontend._CLASS_HEAD.finditer(text):
        try:
            spans.append((head.end(), frontend._matching(code, head.end() - 1), head.group(2)))
        except ValueError:
            continue
    return spans


def _named_where_they_throw(text: str, frontend) -> str:
    """The builds that may throw under their other names, all the way out.

    A container of containers copies its elements with a copy that is itself
    one of these, and a class with a copy of its own that fills a vector has
    one that throws because `push_back` now does. So it is read again until
    nothing more is found.
    """

    frontend._HOLDS_WHAT_THROWS.clear()
    while True:
        throwing = frontend._throwing_names(text, refuse=False)
        reading = _Reading(text, frontend)
        raising = reading.raising(throwing)
        frontend._COPIES_THAT_THROW.clear()
        frontend._COPIES_THAT_THROW.update(
            name for name, kinds in raising.items() if "copy" in kinds
        )
        code = frontend._without_literals(text)
        holding = {
            owner for owner in reading.holds
            if raising.get(reading.element_of(owner))
            or reading.element_of(owner) in throwing
        }
        edits = []
        for found in _BUILDS.finditer(code):
            owner = reading.owner_at(found.start())
            if owner not in holding:
                continue
            kinds = raising.get(reading.element_of(owner), set())
            built = found.group(1)
            if (
                ("copy" in kinds and built in ("__py2bin_copy_into", "__py2bin_relocate_into"))
                or ("move" in kinds and built in ("__py2bin_move_into", "__py2bin_relocate_into"))
                or ("default" in kinds and built == "__py2bin_default_into")
            ):
                edits.append((found.start(1), found.end(1), MAY_THROW[built]))
        for found in _A_PART_COPIED.finditer(code):
            if "copy" in raising.get(found.group(2), ()):
                edits.append((
                    found.start(1), found.end(1), MAY_THROW["__py2bin_copy_into"]
                ))
        for start, end, written in sorted(edits, reverse=True):
            text = text[:start] + written + text[end:]
        if not edits and holding <= frontend._HOLDS_WHAT_THROWS:
            return text
        frontend._HOLDS_WHAT_THROWS.update(holding)
