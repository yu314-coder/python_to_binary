"""What a `std::thread` is given to run, as the function a platform starts.

A platform starts a thread at a function taking one pointer. C++ starts one
at anything callable, with whatever it is to be called with, and the thread
has copies of all of it: `std::thread(f, a)` copies `f` and `a` before it
answers, and what they were copied from may be gone by the time the thread
runs. So a class is written here for each place a thread is started, holding
the copies, with a function that takes a pointer to one of them, makes the
call and destroys it.

Held by address instead, a lambda started from a function that then returned
was read out of a stack frame that was no longer there.

Which shape a call has is decided here and not while running, which is why
the thread object itself holds only a handle.
"""

from __future__ import annotations

import re

from . import cpp_frontend as front

#: What the function a thread starts at is called, and a number.
ENTRY = "__py2bin_thread_run_"
#: What one says when it has run, for what was kept for it alone.
OVER = "__py2bin_thread_over"
#: What <thread> calls the function that starts one and answers it.
MADE = "__py2bin_thread_made"

#: `thread worker(`, `thread worker{`, `thread(` and `thread{`.
_STARTED = re.compile(r"(?<![.\w>~])thread\s*(?:([A-Za-z_]\w*)\s*)?([({])")
#: `workers.emplace_back(`: what holds it is read back from the dot.
_PLACED = re.compile(r"(?:\.|->)\s*(emplace_(?:back|front))\s*\(")
#: `make_unique<thread>(`.
_HELD_BY_ONE = re.compile(r"(?<![.\w>])make_(?:unique|shared)\s*<\s*thread\s*>\s*\(")
#: `: worker(f)`, as the initialiser-list pass leaves it.
_A_MEMBER_BUILT = re.compile(r"__py2bin_member_init\s*(\()\s*([A-Za-z_]\w*)\s*,")
#: `int count`, `const string &name`: a parameter and not an argument.
_A_PARAMETER = re.compile(
    r"(?:const\s+)?[A-Za-z_]\w*(?:\s*<.*>)?(?:\s*[*&]+\s*|\s+)(?:const\s+)?[A-Za-z_]\w*"
    r"(?:\s*=.*)?",
    re.S,
)
_A_MEMBER = re.compile(r"&\s*([A-Za-z_]\w*(?:\s*<.*>)?)\s*::\s*([A-Za-z_]\w*)", re.S)
_A_FUNCTION = re.compile(r"&?\s*([A-Za-z_]\w*)(\s*<[^;{}()]*>)?")
_BY_REFERENCE = re.compile(r"c?ref\s*\(")


def started(text: str, filename: str, copies: bool = False) -> str:
    """`text` with each thread it starts given a function to start at.

    One started inside a template is of types nobody has said yet, and is left
    until the `copies` are written out, when this is asked again.
    """

    if not re.search(r"(?<![.\w>])(?:class|struct)\s+thread\b", text):
        return text
    made: "list[str]" = []
    moves: "set[str] | None" = set() if copies else None
    before = len(re.findall(rf"static long {ENTRY}\d+\(", text))
    at = 0
    while True:
        bare = front._without_literals(text)
        found = _next_started(text, bare, at)
        if found is None:
            break
        kind, begins, opening, closing, name = found
        at = opening + 1
        given = [
            one.strip()
            for one in front._split_arguments(text[opening + 1: closing])
            if one.strip()
        ][kind == "member":]
        if not given or _is_one_already(given, text, begins):
            continue
        if front._in_force_at(text, begins).parameters:
            continue
        entry, handed = _written_for(
            given, text, begins, filename, made, before + len(made) + 1, moves
        )
        call = f"{MADE}({entry}, {handed})"
        if kind == "named":
            ends = closing + 1
            text = f"{text[:begins]}thread {name}; {name}.__begin({entry}, {handed}){text[ends:]}"
        elif kind == "value":
            text = text[:begins] + call + text[closing + 1:]
        elif kind == "member":
            text = f"{text[:opening + 1]}{name}, {call}{text[closing:]}"
        else:
            # What holds it builds it in place, from one that is made.
            text = text[:opening + 1] + call + text[closing:]
        # What was handed over may start one of its own.
        at = begins
    if not made:
        return text
    text = front._above_the_first_use(text, "\n".join(made))
    if copies:
        return front._with_the_hand_over(text, moves) if moves else text
    return front._with_the_hand_over(text)


def _next_started(text: str, bare: str, at: int):
    """The next place from `at` a thread is given something, or None.

    (what kind of place, where it begins, where what it is given opens and
    closes, the name it is declared under).
    """

    nearest = None
    for pattern in (_STARTED, _PLACED, _HELD_BY_ONE, _A_MEMBER_BUILT):
        for match in pattern.finditer(bare, at):
            opening = match.start(1) if pattern is _A_MEMBER_BUILT else match.end() - 1
            closing = _closes(bare, opening)
            if closing < 0:
                continue
            name = match.group(1) if pattern is _STARTED else None
            if pattern is _STARTED:
                kind = _how_it_is_written(bare, match, closing)
            elif pattern is _PLACED:
                kind = "held" if _holds_threads(text, bare, match.start()) else None
            elif pattern is _A_MEMBER_BUILT:
                name = match.group(2)
                kind = "member" if _is_a_thread_member(text, name, match.start()) else None
            else:
                kind = "held"
            if kind is None:
                continue
            if nearest is None or match.start() < nearest[1]:
                nearest = (kind, match.start(), opening, closing, name)
            break
    return nearest


def _closes(bare: str, opening: int) -> int:
    if bare[opening] == "(":
        return front._closing_paren(bare, opening)
    try:
        return front._matching(bare, opening) - 1
    except ValueError:
        return -1


def _how_it_is_written(bare: str, match: "re.Match[str]", closing: int) -> "str | None":
    """`named`, `value`, or `held` for `new thread(...)`; None for no thread."""

    before = bare[max(0, match.start() - 200): match.start()].rstrip()
    if re.search(r"(?<![.\w>])(?:class|struct|typename|enum)$", before):
        return None
    if match.group(2) == "(" and front._is_a_definition(bare, closing):
        return None
    if match.group(1) is None:
        return "held" if re.search(r"(?<![.\w>])new$", before) else "value"
    if match.group(2) == "(":
        inside = [
            one.strip()
            for one in front._split_arguments(bare[match.end(): closing])
            if one.strip()
        ]
        # `thread start(int n);` declares a function answering one.
        if inside and all(
            _A_PARAMETER.fullmatch(one) or one in front._TYPE_WORDS for one in inside
        ):
            return None
    return "named"


def _holds_threads(text: str, bare: str, dot: int) -> bool:
    """Whether what stands in front of the dot is a container of threads."""

    index = dot
    while index > 0:
        char = bare[index - 1]
        if char in ")]":
            depth, index = 1, index - 1
            while index > 0 and depth:
                index -= 1
                depth += (bare[index] in ")]") - (bare[index] in "([")
        elif char.isalnum() or char in "_.":
            index -= 1
        elif char == ">" and bare[index - 2: index] == "->":
            index -= 2
        else:
            break
    holder = text[index:dot].strip()
    holds = front._deduced_type(holder, text, dot) if holder else None
    return holds is not None and re.search(
        r"(?:<\s*thread\s*>|\w__thread)[\s*&]*$", holds
    ) is not None


def _is_a_thread_member(text: str, name: str, at: int) -> bool:
    """Whether the class `at` stands in has a thread of that name."""

    owner = front._enclosing_class(text, at)
    for head in front._CLASS_HEAD.finditer(text) if owner is not None else ():
        if head.group(2) == owner:
            body = text[head.end(): front._matching(text, head.end() - 1) - 1]
            return re.search(
                rf"(?<![.\w>])thread\s+(?:[A-Za-z_]\w*\s*,\s*)*{re.escape(name)}\s*[;,]",
                front._at_its_own_level(front._without_literals(body)),
            ) is not None
    return False


def _is_one_already(given: "list[str]", text: str, at: int) -> bool:
    """`thread b(std::move(a))`: made from another, which is its own business."""

    if len(given) != 1:
        return False
    if re.match(rf"(?:{MADE}|thread)\s*[({{]", given[0]):
        return True
    return _plain(front._deduced_type(given[0], text, at)) == "thread"


def _plain(held: "str | None") -> str:
    """The class a type names, without what is said around it."""

    return re.sub(r"\b(?:const|struct|class|volatile)\b|[*&]", " ", held or "").strip()


def _value_of(held: "str | None") -> "str | None":
    """The type of a copy of what a value read as `held` is."""

    if held is None:
        return None
    if getattr(held, "reference", False) or getattr(held, "answers_a_reference", False):
        held = re.sub(r"\*\s*$", "", held)
    held = held.replace("&", " ").strip()
    return held if "*" in held else re.sub(r"\bconst\b", " ", held).strip()


def _by_reference(spelled: str) -> "str | None":
    """What `ref(x)` and `cref(x)` hold the address of."""

    found = _BY_REFERENCE.match(spelled)
    if found is None or front._closing_paren(spelled, found.end() - 1) != len(spelled) - 1:
        return None
    return spelled[found.end(): -1].strip()


def _is_an_object(held: str, text: str) -> bool:
    """Whether a value of that type is of a class, which may be moved."""

    return "*" not in held and _class_text(held, text) is not None


def _class_text(kind: str, text: str) -> "str | None":
    """The body of the class a type names, or of what it is a copy of.

    A copy of a template is spelled `box<int>` where the program wrote it and
    `box__int` once it has been read.
    """

    name = kind.partition("<")[0].strip()
    longest = None
    for head in front._CLASS_HEAD.finditer(text):
        one = head.group(2)
        if (one == name or name.startswith(f"{one}__")) and (
            longest is None or len(one) > len(longest.group(2))
        ):
            longest = head
    if longest is None:
        return None
    return text[longest.end(): front._matching(text, longest.end() - 1)]


def _answers_an_arrow(kind: str, text: str) -> bool:
    """Whether a class has an `operator->`, as a smart pointer does."""

    body = _class_text(kind, text)
    return body is not None and re.search(r"\boperator\s*->", body) is not None


def _written_for(
    given: "list[str]", text: str, at: int, filename: str, made: "list[str]",
    number: int, moves: "set[str] | None",
) -> "tuple[str, str]":
    """The function a thread on `given` starts at, and what that is handed."""

    entry, pack = f"{ENTRY}{number}", f"__py2bin_thread_args_{number}"
    first, bound = given[0], given[1:]
    #: (type, name, what it is built from) of each thing the thread holds.
    held: "list[tuple[str, str, str]]" = []

    def cannot(what: str) -> front.CppTranslationError:
        return front.CppTranslationError(
            filename, front._line_of(text, at),
            f"a thread is started here on `{first}`, and py2bin cannot read "
            f"the type of `{what}`. The thread is given a copy of it, and a "
            f"copy needs a type; give it a variable of its own and pass that",
        )

    def hold(name: str, spelled: str) -> str:
        """Held as `name`; answers how the call reads it back."""

        reached = _by_reference(spelled)
        kind = _value_of(front._deduced_type(reached or spelled, text, at))
        if kind is None:
            raise cannot(reached or spelled)
        if reached is not None:
            held.append((f"{kind} *", name, f"&({reached})"))
            return f"(*__py2bin_{name})"
        held.append((kind, name, spelled))
        return f"__py2bin_{name}"

    member = _A_MEMBER.fullmatch(first)
    function = _A_FUNCTION.fullmatch(first)
    if member is not None and bound:
        owner, method = member.group(1).strip(), member.group(2)
        on, bound = bound[0], bound[1:]
        reached = _by_reference(on)
        kind = _value_of(front._deduced_type(reached or on, text, at))
        if reached is not None:
            held.append((f"{owner} *", "on", f"&({reached})"))
            called = f"__py2bin_on->{method}"
        elif kind is None or "*" in kind or on == "this" or on.startswith("&"):
            held.append((f"{owner} *", "on", on))
            called = f"__py2bin_on->{method}"
        else:
            held.append((kind, "on", on))
            called = f"__py2bin_on{'->' if _answers_an_arrow(kind, text) else '.'}{method}"
    elif (
        function is not None
        and (
            function.group(2) is not None
            or front._declared_return(text, None, function.group(1)) is not None
        )
        and (
            first.startswith("&")
            or function.group(2) is not None
            or not front._a_variable_first(first, text, at)
        )
    ):
        # Called by its name: there is nothing of it to hold.
        called = first.lstrip("& ")
    else:
        called = hold("on", first)
    passing = [hold(f"a{index}", one) for index, one in enumerate(bound)]
    if not held:
        made.append(
            f"static long {entry}(void *__py2bin_given) {{ {called}(); {OVER}(); return 0; }}"
        )
        return entry, "0"

    def moved(kind: str, name: str) -> str:
        if moves is not None and _is_an_object(kind, text):
            # The templates are written out: the copy is asked for by name.
            moves.add(kind)
            return f"{front._TAKEN}__{kind}({name})"
        return f"{front._TAKEN}({name})" if _is_an_object(kind, text) else name

    members = "".join(f"    {kind} {name};\n" for kind, name, _from in held)
    parameters = ", ".join(f"{kind} v_{name}" for kind, name, _from in held)
    # Each built rather than assigned, in the form the initialiser-list pass
    # leaves: that pass has run already. One of these may be of a class that
    # cannot be made empty and filled in afterwards.
    built = " ".join(
        f"{front._MEMBER_INIT}({name}, {moved(kind, f'v_{name}')});"
        for kind, name, _from in held
    )
    # Through locals: a call on `__py2bin_a->on` is not one the pass that
    # writes calls on objects reads. And taken out of the pack, as the
    # thread takes them, so a parameter by value may be what cannot be copied.
    reading = " ".join(
        f"{kind} {'&' if _is_an_object(kind, text) else ''}__py2bin_{name} = __py2bin_a->{name};"
        for kind, name, _from in held
    )
    for index, (kind, name, _from) in enumerate(held[len(held) - len(passing):]):
        if passing[index] == f"__py2bin_{name}":
            passing[index] = moved(kind, passing[index])
    names = ", ".join(moved(kind, f"v_{name}") for kind, name, _from in held)
    made.append(
        f"class {pack} {{\npublic:\n{members}"
        f"    {pack}({parameters}) {{ {built} }}\n}};\n"
        # Made by a function, so that one started by `new thread(f)` is not
        # one `new` written inside another.
        f"static void *{pack}_made({parameters}) {{ "
        f"{pack} *__py2bin_a = new {pack}({names}); return (void *)__py2bin_a; }}\n"
        f"static long {entry}(void *__py2bin_given) {{ "
        f"{pack} *__py2bin_a = ({pack} *)__py2bin_given; {reading} "
        f"{called}({', '.join(passing)}); delete __py2bin_a; {OVER}(); return 0; }}"
    )
    # A lambda written where the thread is started has nobody else to be for.
    values = [
        moved(kind, source) if re.fullmatch(r"__py2bin_lambda_\d+__made", source) else source
        for kind, _name, source in held
    ]
    return entry, f"{pack}_made({', '.join(values)})"
