"""The object a method is called on, reached before its arguments are made.

    lists[key].push_back(to_string(lists.size()));

C++ reaches `lists[key]` first, and that puts the key in the map: the size it
then writes down counts it. An argument that is an object is made in a
statement ahead of the call, and so was made ahead of everything in it. Here
what the call is made on is given a name first:

    vector<string> &left__first_1 = lists[key];
    left__first_1.push_back(to_string(lists.size()));
"""

from __future__ import annotations

from typing import Any

from . import patterns as re

_CALLS = re.compile(r"(?<!\w)(?!(?:sizeof|alignof|decltype|noexcept)\b)[A-Za-z_]\w*\s*\(")
_ACTS = re.compile(r"(?<!\w)[A-Za-z_]\w*\s*\(|\+\+|--")
_ASSIGNS = re.compile(r"__py2bin_op_(?:[a-z]+_)?assign(?:__|$)")
_NAME = re.compile(r"\s*[A-Za-z_]\w*")
_STEP = re.compile(r"\s*(\.|->)\s*([A-Za-z_]\w*)\s*(\()?|\s*(\[)|\s*(\()")


def named(text: str, F: Any) -> str:
    """The text with each such object named ahead of its statement."""

    counter = 0
    for _round in range(F._HOIST_ROUNDS):
        code = F._without_literals(text)
        edits: "list[tuple[int, int, int, str]]" = []
        for found in re.finditer(r"(?<=[;{}])\s*(?=[A-Za-z_])", code):
            at, _labelled = F._past_labels(code, found.end())
            returned = re.compile(r"return\b\s*").match(code, at)
            begins = returned.end() if returned is not None else at
            ends = F._statement_end(code, begins)
            if ends < 0 or code[ends] != ";" or "(" not in code[begins:ends]:
                continue
            if re.compile(r"(?:for|while|if|switch|catch|do|else|using|typedef|static)\b").match(
                code, begins
            ):
                continue
            level = F._outside_brackets(code[begins:ends])
            given = F._AN_ASSIGNMENT.search(level)
            if given is not None and not _ACTS.search(code[begins + given.end(): ends]):
                # `m[key][to_string(m.size())] = 1`: the place is all there is.
                ends = begins + given.start()
            elif given is not None:
                if _ACTS.search(code[begins: begins + given.start()]) or "[" in level[: given.start()]:
                    continue
                begins += given.end()
            begins += len(code[begins:ends]) - len(code[begins:ends].lstrip())
            shut = _receiver_ends(code, begins, ends, text, F)
            if shut is None:
                continue
            said = text[begins:shut].strip()
            if _is_handed_objects(code, begins, shut, text, at, F):
                continue  # they live to the end of the statement, and what it answers may be one
            read = F._deduced_type_read(said, text, at)
            answers = getattr(read, "answers_a_reference", False)
            if answers:  # spelled as the pointer its C is
                read = read.rstrip()[:-1]
            kind = re.sub(r"\b(?:struct)\b|&", " ", read or "").strip()
            if not kind or kind == "void" or getattr(read, "array", 0):
                continue
            if "*" not in kind and not (said.endswith("]") or answers):
                continue
            edits.append((at, begins, shut, kind))
        if not edits:
            return text
        for at, begins, shut, kind in sorted(edits, reverse=True):
            counter += 1
            name = f"left__first_{counter}"
            held = f"{kind} {name}" if "*" in kind else f"{kind} &{name}"
            text = f"{text[:at]}{held} = {text[begins:shut].strip()}; {text[at:begins]}{name}{text[shut:]}"
    return text


def _is_handed_objects(code: str, begins: int, shut: int, text: str, at: int, F: Any) -> bool:
    """Whether a call in the receiver is handed an object made for it.

    `longer("ab", s).append(...)`, `q.add(make(1)).add(make(2))`.
    """

    place = begins
    while (called := _CALLS.search(code, place, shut)) is not None:
        closes = F._closing_paren(code, called.end() - 1)
        if closes < 0:
            return True
        for one in F._split_arguments(text[called.end(): closes]):
            one = one.strip()
            if not one or one.isidentifier() or one.replace(".", "").isdigit():
                continue
            read = F._deduced_type_read(one, text, at)
            plain = re.sub(r"\b(?:const|volatile|struct)\b|&", " ", read or "").strip()
            if not plain or re.fullmatch(r"(?:unsigned |signed )?char\s*\*", plain):
                return True
            if (
                "*" not in plain and plain.isidentifier()
                and next(F._heads_of(text, plain), None) is not None
                and (one.endswith((")", "}")) or not F._has_an_address(one))
                and not getattr(read, "answers_a_reference", False)
            ):
                return True
        place = called.end()
    return False


def _receiver_ends(code: str, at: int, ends: int, text: str, F: Any) -> "int | None":
    """Past what the first such call from `at` is made on."""

    first = _NAME.match(code, at)
    if first is None:
        return None
    place = first.end()
    acts = False
    while place < ends:
        step = _STEP.match(code, place)
        if step is None:
            return None
        if step.group(4):
            shut = _closes(code, step.end() - 1)
            if shut < 0:
                return None
            if acts and code[place - 1] == "]" and _CALLS.search(code[step.end(): shut]):
                return place
            acts = acts or bool(_ACTS.search(code[step.end(): shut])) or _finds_by_key(
                text[at:place], text, at, F
            )
            place = shut + 1
            continue
        if step.group(3) or step.group(5):
            shut = F._closing_paren(code, step.end() - 1)
            if shut < 0:
                return None
            if step.group(3) and _ASSIGNS.match(step.group(2)):
                return None  # an operator by its name, whose right side is first
            if step.group(3) and acts and _CALLS.search(code[step.end(): shut]):
                return place
            acts = True
            place = shut + 1
            continue
        place = step.end()
    return None


def _closes(code: str, at: int) -> int:
    depth = 0
    for index in range(at, len(code)):
        depth += (code[index] in "[({") - (code[index] in "])}")
        if depth == 0:
            return index
    return -1


def _finds_by_key(said: str, text: str, at: int, F: Any) -> bool:
    """Whether a subscript of this may add to it, as a map's does.

    One that only looks is written for a const object as well.
    """

    held = re.sub(r"\b(?:const|volatile|struct)\b|&", " ", F._deduced_type(said.strip(), text, at) or "").strip()
    if not held.isidentifier():
        return False
    head = next(F._heads_of(text, held), None)
    if head is None:
        return False
    code = F._without_literals(text)
    opens = code.find("{", head.start())
    try:
        body = code[opens: F._matching(code, opens)]
    except ValueError:
        return False
    subscripts = list(re.finditer(r"operator\s*\[\s*\]\s*\([^()]*\)\s*(const\b)?", body))
    return bool(subscripts) and not any(one.group(1) for one in subscripts)


_BUILT = re.compile(r"(?<=[;{}])\s*(?:const\s+)?([A-Za-z_]\w*)\s+[A-Za-z_]\w*\s*(\()")
#: A list, as it is written or as the call of what fills an object from one.
_LISTED = re.compile(r"(?:=|\(|,|[A-Za-z_]\w*)\s*(\{)|\b__py2bin_(?:filled|listed)_\d+\s*(\()")


def arguments_in_order(text: str, F: Any) -> str:
    """`Row row{next(), to_string(next())};` with its values made in order.

    C++ makes what stands in braces from left to right. An object among them
    is made in a statement of its own, ahead of a number written before it:
    what comes before the last of those is given a name ahead of it.
    """

    code = F._without_literals(text)
    counter = 0
    #: Where each list ends, and what is written at which places before it.
    edits: "list[tuple[int, list[tuple[int, int, str]]]]" = []
    for found in re.finditer(r"(?<=[;{}])\s*(?=[A-Za-z_])", code):
        at = found.end()
        if edits and at < edits[-1][0]:
            continue
        ends = _statement_of_values(code, at, F)
        if ends < 0:
            continue
        built = _BUILT.match(code, found.start())
        if built is not None and (
            built.group(1) not in F._NOT_A_TYPE
            and next(F._heads_of(text, built.group(1)), None) is not None
        ):
            opens = built.start(2)
        else:
            if re.compile(
                r"(?:for|while|if|switch|catch|do|else|using|typedef|static|struct|class|enum|union"
                r"|namespace|template|extern|return|case|default|public|private|protected)\b"
            ).match(code, at):
                continue
            listed = _LISTED.search(code, at, ends)
            if listed is None or _ACTS.search(code[at: listed.start()]) and not re.fullmatch(
                r"[\w.\s]*(?:->[\w.\s]*)*[\w]+\s*\(?\s*(?:[A-Za-z_]\w*\s*)?", code[at: listed.start()]
            ):
                continue
            opens = max(listed.start(1), listed.start(2))
        shut = _closes(code, opens)
        if shut < 0 or shut > ends or ";" in code[opens:shut]:
            continue
        leaves = [
            (begin, end) for begin, end in _leaves(code, opens, shut)
            if _ACTS.search(code[begin:end])
        ]
        if len(leaves) < 2:
            continue
        kinds = [
            re.sub(
                r"\b(?:const|volatile|struct)\b|&", " ",
                F._deduced_type(text[begin:end].strip(), text, at) or "",
            ).strip()
            for begin, end in leaves
        ]
        objects = [
            index for index, kind in enumerate(kinds)
            if kind and next(F._heads_of(text, kind), None) is not None
        ]
        if not objects or not objects[-1]:
            continue
        ahead = list(zip(leaves, kinds))[: objects[-1]]
        if any(
            not kind or kind == "void"
            or index in objects and not F._is_a_shipped_class(kind.split("__")[0])
            for index, (_place, kind) in enumerate(ahead)
        ):
            continue
        said, places = "", []
        for (begin, end), kind in ahead:
            counter += 1
            said += f"{kind} given__first_{counter} = {text[begin:end].strip()}; "
            places.append((begin, end, f"given__first_{counter}"))
        edits.append((shut, [(at, at, said), *places]))
    for _shut, places in reversed(edits):
        for begin, end, written in reversed(places):
            text = text[:begin] + written + text[end:]
    return text


def _statement_of_values(code: str, at: int, F: Any) -> int:
    """Where the statement at `at` ends, one that is no block; or -1."""

    ends = F._statement_end(code, at)
    return ends if ends >= 0 and code[ends] == ";" else -1


def _leaves(code: str, opens: int, shut: int) -> "list[tuple[int, int]]":
    """Each value between two braces or parentheses, inner lists opened up."""

    found, begin, depth, index = [], opens + 1, 0, opens + 1
    while index <= shut:
        one = code[index]
        if index == shut or one == "," and not depth:
            value = code[begin:index]
            inner = re.match(r"\s*(?:(?:[A-Za-z_]\w*\s*)?\{|__py2bin_(?:filled|listed)_\d+\s*\()", value)
            if inner is not None and _closes(code, begin + inner.end() - 1) == begin + len(value.rstrip()) - 1:
                found += _leaves(code, begin + inner.end() - 1, begin + len(value.rstrip()) - 1)
            elif value.strip():
                lead = len(value) - len(value.lstrip())
                found.append((begin + lead, begin + len(value.rstrip())))
            begin = index + 1
        else:
            depth += (one in "([{") - (one in ")]}")
        index += 1
    return found
