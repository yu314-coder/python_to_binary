"""Braces handed to a class that takes a list, wherever they are written.

    struct Row { Row(int n, int of); Row(std::initializer_list<int> each); };
    struct Page { int number; Row row; };

    Page p{1, {3, 4}};          Page p{1, Row(as a list, 3, 4)};
    return {3, 4};              return Row(as a list, 3, 4);
    Row rows[] = {{3, 4}};      Row rows[] = {Row(as a list, 3, 4)};

C++ gives the braces to the constructor that takes a list, and only where
there is none to the one that takes two numbers. So the class is given one more
constructor for each count, which takes the values, lays them side by side and
hands the one that was written a view of them; a null pointer to a type of its
own says which is meant. Only a class with another constructor that could be
taken for it is written out like this: of the rest the braces can mean one
thing.
"""

from __future__ import annotations

from . import patterns as re
from .cpp_aggregates import _KIND
from .cpp_elements_in_place import _Structs, _an_expression, _apart

_A_LIST = re.compile(r"(?:const\s+)?(?:struct\s+)?(?:std\s*::\s*)?initializer_list(?:\s*<\s*|__)(.+?)(?:\s*>|(?=[\s&]))\s*(?:const\b)?\s*&{0,2}\s*(?:[A-Za-z_]\w*)?\s*$")
_A_TYPE = r"(?:(?:[A-Za-z_]\w*\s*::\s*)*[A-Za-z_]\w*)"
_TAG = "__py2bin_as_a_list"
_ROW = "__py2bin_row_"
_SAID = f"(const {_TAG} *)0"


def _plainly(kind: str) -> str:
    """A type with nothing said of it but which it is."""

    kind = re.sub(r"\b(?:const|volatile|struct|class|typename|static|inline|constexpr|extern|virtual|explicit|mutable)\b", " ", kind)
    kind = re.sub(r"[A-Za-z_]\w*\s*::\s*", "", kind)
    return re.sub(r"\s*([<>,*&])\s*", r"\1", kind).strip().rstrip("&").strip()


class _Classes:
    def __init__(self, text: str, F):
        self.F = F
        self.text = text
        self._templates: "list | None" = None
        self.bare = bare = F._without_literals(text)
        self.structs = _Structs(F, text)
        #: Of each class: the parameters its template takes, its constructors'
        #: parameters, and where its body is.
        self.takes: "dict[str, list[str]]" = {}
        self.begun: "dict[str, list[list[str]]]" = {}
        self.where: "dict[str, tuple[int, int, int]]" = {}
        #: What the list holds that it takes.
        self.lists: "dict[str, str]" = {}
        self.also = {
            (one.group(1) or one.group(4)): _plainly(one.group(2) or one.group(3))
            for one in re.finditer(
                rf"\busing\s+([A-Za-z_]\w*)\s*=\s*([^;{{}}()]+);|\btypedef\s+([^;{{}}()]+?)\s*\b([A-Za-z_]\w*)\s*;", bare
            )
        }
        self.shipped = shipped = F._classes_shipped()
        for head in F._CLASS_HEAD.finditer(bare):
            name = head.group(2)
            ends = F._matching(bare, head.end() - 1)
            inside = text[head.end(): ends - 1]
            if name in self.where:
                continue
            self.where[name] = (head.start(), head.end(), ends)
            takes = re.search(r"\btemplate\s*<([^{};]*)>\s*$", bare[max(0, head.start() - 300): head.start()])
            self.takes[name] = [] if takes is None else [
                one.split("=")[0].split()[-1].lstrip(".") for one in _apart(takes.group(1)) if one.strip()
            ]
            level = re.sub(r"~\s*\w+", lambda one: " " * len(one.group()), F._at_its_own_level(F._without_literals(inside)))
            begun = []
            for one in re.finditer(rf"(?<![\w.>]){re.escape(name)}\s*\(", F._without_literals(inside)):
                if one.start() < len(level) and not level[one.start()].strip():
                    continue
                shut = F._closing_paren(F._without_literals(inside), one.end() - 1)
                if shut > 0 and re.match(r"\s*(?:noexcept\b[^:{;]*)?[:{;=]", inside[shut + 1:]):
                    begun.append([each.strip() for each in _apart(inside[one.end(): shut]) if each.strip()])
            self.begun[name] = begun
            held = {
                found.group(1).strip() for each in begun
                if each and all("=" in later for later in each[1:])
                for found in [_A_LIST.match(each[0])] if found is not None
            }
            if len(held) == 1:
                self.lists[name] = held.pop()
        #: The ones another constructor could be taken for.
        self.ours = {
            name for name in self.lists if name not in shipped and not name.startswith("__")
            and any(self.rivals(name, count) for count in range(1, 9))
        }

    def named_by_templates(self, at: int) -> "set[str]":
        """The type parameters of the templates `at` is written in."""

        F, bare = self.F, self.bare
        if self._templates is None:
            self._templates = []
            for head in re.finditer(r"\btemplate\s*<", bare):
                shut = F._closing_angle(bare, head.end() - 1)
                opens = re.compile(r"[{;]").search(bare, shut) if shut > 0 else None
                if opens is not None and opens.group() == "{":
                    self._templates.append((
                        head.start(), F._matching(bare, opens.start()),
                        set(re.findall(r"\b(?:typename|class)\s*(?:\.\.\.)?\s*([A-Za-z_]\w*)", bare[head.end(): shut])),
                    ))
        return set().union(*(names for start, ends, names in self._templates if start <= at < ends))

    def rivals(self, name: str, count: int) -> bool:
        return any(
            sum("=" not in one for one in each) <= count <= len(each)
            and not (each and (_A_LIST.match(each[0]) or _TAG in each[0]))
            and not (len(each) == 1 and _plainly(re.sub(r"\w+\s*$", "", each[0])).partition("<")[0] == name)
            for each in self.begun[name]
        )

    def apart(self, kind: str) -> "tuple[str, list[str]]":
        kind = _plainly(kind)
        for _each in range(4):
            if kind not in self.also:
                break
            kind = self.also[kind]
        shaped = re.fullmatch(r"([A-Za-z_]\w*)<(.*)>", kind, re.S)
        if shaped is None:
            return kind, []
        return shaped.group(1), [one.strip() for one in _apart(shaped.group(2))]

    def type_of(self, value: str, at: int) -> "str | None":
        """What a value is, a copy of a template said as the template is."""

        held = self.F._deduced_type(value, self.text, at)
        if held is None:
            return self.element_of(value, at)
        plain = _plainly(held).replace("*", "")
        if "<" not in plain and "__" in plain and plain not in self.where:
            said = self.F._as_the_template_spells_it(self.bare, plain, set(self.where))
            if said:
                return said + "*" * held.count("*")
        return held

    def element_of(self, value: str, at: int) -> "str | None":
        """What `rows["a"]` is, by what the `[]` of its class answers."""

        bare = self.F._without_literals(value)
        opens, depth = len(bare) - 1, 0
        while bare.endswith("]") and opens > 0:
            depth += (bare[opens] == "]") - (bare[opens] == "[")
            if not depth:
                break
            opens -= 1
        if depth or opens <= 0 or not bare.endswith("]"):
            return None
        name, given = self.apart(self.type_of(value[:opens].strip(), at) or "")
        if name not in self.where:
            return None
        _start, begins, ends = self.where[name]
        answers = re.search(
            r"(?:^|[;{}:])\s*((?:const\s+)?[A-Za-z_][\w<>, ]*?)\s*&?\s*operator\s*\[\s*\]", self.bare[begins:ends]
        )
        return None if answers is None else self.filled(name, given, _plainly(answers.group(1)))

    def filled(self, name: str, given: "list[str]", kind: str) -> str:
        means = dict(zip(self.takes.get(name, []), given))
        return re.sub(r"[A-Za-z_]\w*", lambda one: means.get(one.group(), one.group()), kind)

    def within(self, kind: str, count: int) -> "list[tuple[str, int]]":
        """What each of `count` values in the braces of a `kind` is for."""

        name, given = self.apart(kind)
        if name not in self.where or "*" in kind:
            return []
        if name in self.lists:
            return [(self.filled(name, given, self.lists[name]), 0)] * count
        members = self.structs.plain.get(name)
        if members is None and name in self.shipped and not self.begun[name]:
            _start, begins, ends = self.where[name]
            members = self.structs.members(self.text, self.bare, begins, ends - 1)
        if members is not None:
            return [(self.filled(name, given, one[0]), one[1]) for one in members[:count]]
        for method in ("push_back", "insert") if name in self.shipped else ():
            put = {
                _plainly(F_parameter(one[0])) for one in self.F._parameter_lists(self.text, name, method) if len(one) == 1
            }
            if len(put) == 1:
                return [(self.filled(name, given, put.pop()), 0)] * count
        fitting = {
            tuple(_plainly(re.sub(r"(?<=[\w>&\s])\b[A-Za-z_]\w*\s*$", "", one.split("=")[0])) for one in each[:count])
            for each in self.begun[name]
            if sum("=" not in one for one in each) <= count <= len(each)
            # One a template stands before takes what it is given.
            and not any(re.search(r"\b__[A-Z]\w*\b", one) for one in each)
        }
        fitting = {each for each in fitting if not (count == 1 and each[0].partition("<")[0] == name)}
        if len(fitting) == 1:
            return [(self.filled(name, given, one), 0) for one in fitting.pop()]
        return []

    def could_hold(self, element: str, values: "list[str]", at: int) -> bool:
        F = self.F
        inside = ", ".join(values)
        if not F._could_be_elements(element, inside, self.text, at):
            return False
        words = element.replace("const", " ").split()
        if all(word in F._ARITHMETIC_WORDS for word in words):
            return True
        owner = self.apart(element)[0]
        for value in values:
            if value.startswith("{") or re.match(rf"(?:std\s*::\s*)?{re.escape(owner)}\s*(?:<[^;]*>)?\s*[({{]", value):
                continue
            if re.match(r'(?:u8|[LuU])?"', value):
                if owner != "string" and "*" not in element and not any(
                    len(one) == 1 and re.search(r"\bchar\b|\bstring\b", one[0]) for one in self.begun.get(owner, [])
                ):
                    return False
                continue
            held = self.type_of(value, at)
            if held is None:
                raise F.CppTranslationError(
                    "<c++>", F._line_of(self.text, at),
                    f"these braces could be a list of {element} or the values of another "
                    f"constructor, and py2bin cannot tell what `{value}` is. Give it a name "
                    "declared with its type first",
                )
            if self.apart(held)[0] != owner and re.sub(r"\s", "", _plainly(held)) != re.sub(r"\s", "", _plainly(element)):
                if owner not in self.begun or not any(
                    len(one) == 1 and F_same(one[0], held) for one in self.begun[owner]
                ):
                    return False
        return True


def F_parameter(one: str) -> str:
    return re.sub(r"(?<=[\w>&*\s])\b[A-Za-z_]\w*\s*$", "", one.split("=")[0]) or one


def F_same(parameter: str, held: str) -> bool:
    return re.sub(r"\s", "", _plainly(F_parameter(parameter))) == re.sub(r"\s", "", _plainly(held))


class _Written:
    def __init__(self, classes: _Classes):
        self.classes = classes
        self.wanted: "set[tuple[str, tuple[int, ...], bool]]" = set()

    def value(self, written: str, kind: str, deep: int, at: int, whole: bool = True) -> str:
        """A value for a `kind`, with every list in its braces made one.

        `whole` is whether the value itself may be a call: not where the
        braces belong to a name being declared.
        """

        F, classes = self.classes.F, self.classes
        bare = F._without_literals(written)
        opened = re.match(rf"\s*({_A_TYPE}\s*(?:<[^;{{}}()]*>)?\s*)?\{{", bare)
        if opened is None or F._matching(bare, opened.end() - 1) != len(bare.rstrip()):
            return written
        if opened.group(1):
            kind, deep = written[opened.start(1): opened.end(1)], 0
        inside = written[opened.end(): len(bare.rstrip()) - 1]
        pieces = F._split_arguments(inside)
        values = [one for one in pieces if one.strip()]
        if not values:
            return written
        if deep:
            fresh = [self.value(one, kind, deep - 1, at) for one in values]
        else:
            held = classes.within(kind, len(values))
            fresh = [
                self.value(one, *held[index], at) if index < len(held) else one
                for index, one in enumerate(values)
            ]
        name, given = classes.apart(kind)
        fits = None
        if (
            whole and not deep and name in classes.ours and "*" not in kind
            and len(given) == len(classes.takes[name])
            and not (len(values) == 1 and self.itself(values[0], name, at))
        ):
            element = classes.filled(name, given, classes.lists[name])
            if set(re.findall(r"[A-Za-z_]\w*", element)) & classes.named_by_templates(at):
                # `W<T>{2, 3}`: a list of a `T` or not, which its copy says.
                return written
            fits = classes.could_hold(element, [one.strip() for one in values], at)
        if fits:
            said = f"<{', '.join(given)}>" if given else ""
            lead = written[: len(written) - len(written.lstrip())]
            rows = [self.row(one) for one in values]
            nested = re.match(r"initializer_list\b", classes.lists[name]) is not None
            if nested and None in rows:
                raise F.CppTranslationError(
                    "<c++>", F._line_of(classes.text, at),
                    f"these braces are the list of lists a {name} takes, and one of its rows is "
                    "empty or is no row in braces. Declare a variable from them first",
                )
            if nested:
                # A list of lists, each row of which is laid out there as well.
                shape: "tuple[int, ...]" = tuple(len(one) for one in rows)
                fresh = [one for row in rows for one in row]
            else:
                shape = (len(values),)
            self.wanted.add((name, shape, nested))
            return f"{lead}{name}{said}({_SAID}, {', '.join(one.strip() for one in fresh)})"
        if (
            whole and not deep and name in classes.ours and "*" not in kind and fits is False
            and not any(one.lstrip().startswith("{") for one in fresh)
            and len(given) == len(classes.takes[name]) and classes.rivals(name, len(values))
        ):
            said = f"<{', '.join(given)}>" if given else ""
            lead = written[: len(written) - len(written.lstrip())]
            return f"{lead}{name}{said}({', '.join(one.strip() for one in fresh)})"
        if fresh == values:
            return written
        return f"{written[: opened.end()]}{', '.join(one.strip() for one in fresh)}}}"

    def row(self, value: str) -> "list[str] | None":
        bare = self.classes.F._without_literals(value).strip()
        if not bare.startswith("{") or self.classes.F._matching(bare, 0) != len(bare):
            return None
        held = [one for one in self.classes.F._split_arguments(value.strip()[1:-1]) if one.strip()]
        return held if held and not any(one.lstrip().startswith("{") for one in held) else None

    def copied(self, written: str, kind: str, at: int) -> bool:
        """`Row other{row};`, which copies the one there is."""

        name = self.classes.apart(kind)[0]
        values = [one for one in self.classes.F._split_arguments(written[1:-1]) if one.strip()]
        return name in self.classes.ours and len(values) == 1 and self.itself(values[0], name, at)

    def itself(self, value: str, name: str, at: int) -> bool:
        held = self.classes.type_of(value.strip(), at)
        return held is not None and self.classes.apart(held)[0] == name


def _sites(classes: _Classes):
    """(where the value starts, its end, what it is for, arrays deep, whole)."""

    F, text, bare = classes.F, classes.text, classes.bare
    bodies = {where[1] - 1: name for name, where in classes.where.items()}

    def shut(at: int) -> int:
        return F._matching(bare, at)

    def in_a_function(at: int) -> bool:
        around = F._enclosing_brace(bare, at)
        return around >= 0 and around not in bodies and re.search(
            r"\b(?:namespace\b[\w\s:]*|extern\s*)$", bare[max(0, around - 200): around]
        ) is None

    known = "|".join(re.escape(one) for one in sorted([*classes.where, *classes.also], key=len, reverse=True))
    for one in re.finditer(
        rf"(?<![\w.~])((?:[A-Za-z_]\w*\s*::\s*)*(?:{known})\b(?:\s*<[^;{{}}()=]*>)?)\s*"
        r"(?:(?<=[\s>])([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)(=)?\s*)?(\{)", bare
    ):
        before = bare[max(0, one.start() - 80): one.start()]
        if re.search(r"\b(?:struct|class|union|enum|namespace|operator)\s*$|->\s*$|(?<!:):\s*(?:(?:public|private|protected|virtual)\s*)*$", before) and not (
            one.group(2) is None and re.search(r"\?[^;{}]*:\s*$", before)
        ):
            continue
        end = shut(one.start(5))
        if one.group(2) is None:
            made_new = re.search(r"\bnew\s*$", before) is not None
            if made_new or _an_expression(bare, one.start(), end, F) or _gone_through(bare, one.start(), F):
                yield one.start(), end, one.group(1), 0, True, ""
            continue
        deep = one.group(3).count("[")
        if not re.compile(r"\s*[;,)]").match(bare, end):
            continue
        outside = not in_a_function(one.start())
        yield one.start(5), end, one.group(1), deep, not deep, "" if one.group(4) else "= " if outside else "named"
    for one in re.finditer(r"\breturn\s*(\{)", bare):
        at = one.start()
        while True:
            at = F._enclosing_brace(bare, at)
            if at < 0 or at in bodies:
                break
            head = re.search(
                r"\)\s*(?:(?:const|noexcept|override|final|mutable)\b\s*)*(?:->\s*([^;{}()]+?))?\s*$", bare[:at][-600:]
            )
            if head is None:
                continue
            if head.group(1):
                yield one.start(1), shut(one.start(1)), head.group(1), 0, True, ""
                break
            opens = _opening(bare, len(bare[:at]) - len(bare[:at][-600:]) + head.start())
            named = re.search(
                rf"(?:^|[;{{}}>]|(?<!:):(?!:))\s*((?:{_A_TYPE})(?:\s*<[^;{{}}()]*>)?)\s*(?<=[\s>])(?:{_A_TYPE}|(?:{_A_TYPE}\s*::\s*)?operator\s*[^\w\s]+|operator\s*\(\s*\))\s*$",
                bare[max(0, opens - 400): opens],
            )
            if named is None or named.group(1).split()[0] in ("if", "for", "while", "switch", "else", "catch"):
                if re.search(r"\b(?:if|for|while|switch|catch)\s*$", bare[max(0, opens - 20): opens]):
                    continue
                break
            yield one.start(1), shut(one.start(1)), named.group(1), 0, True, ""
            break
    for one in re.finditer(r"(?<![\w])([A-Za-z_]\w*)\s*(?:<[^;{}()]*>\s*)?\(", bare):
        closing = F._closing_paren(bare, one.end() - 1)
        if closing < 0 or "{" not in bare[one.end(): closing]:
            continue
        arguments = F._split_arguments(bare[one.end(): closing])
        if not any(each.lstrip().startswith("{") for each in arguments):
            continue
        access = re.before(r"(\.|->)\s*$", bare, one.start())
        owner, given, built = "", [], False
        if access is not None:
            receiver = F._receiver_before(bare, access.start())
            owner, given = classes.apart((classes.type_of(receiver, one.start()) or "").replace("*", ""))
            if receiver.strip() in ("this", "(*this)"):
                owner, given = max(
                    ((where[1], name) for name, where in classes.where.items() if where[1] <= one.start() < where[2]),
                    default=(0, ""),
                )[1], []
            if access.group(1) == "->" and owner in classes.where and given and not F._parameter_lists(text, owner, one.group(1)):
                owner, given = classes.apart(given[0])
            if owner not in classes.where:
                continue
        elif one.group(1) in classes.where:
            owner = one.group(1)
        else:
            # `Line l({1, 2}, {5});`, where `l` is what is declared.
            declared = re.before(rf"(?<![\w.])((?:{known})(?:\s*<[^;{{}}()=]*>)?)\s*(?<=[\s>])$", bare, one.start())
            if declared is not None:
                owner, given = classes.apart(declared.group(1))
                if owner not in classes.where:
                    continue
                built = True
        taken = classes.begun[owner] if built or owner == one.group(1) else F._parameter_lists(text, owner, one.group(1))
        if not owner:
            # A method of the class this is written in, with nothing before it.
            within = [
                name for name, where in classes.where.items() if where[1] <= one.start() < where[2]
            ]
            for name in sorted(within, key=lambda name: -classes.where[name][1]):
                own = F._parameter_lists(text, name, one.group(1))
                if own:
                    taken = own
                    break
        lists = [
            each for each in taken if len(each) >= len(arguments)
            # One a template stands before takes what it is given.
            and not any(re.search(r"\b(?:__[A-Z]\w*|It|Last)\b", every) for every in each)
        ]
        at = one.end()
        for index, each in enumerate(arguments):
            start = at + len(each) - len(each.lstrip())
            at += len(each) + 1
            if not each.lstrip().startswith("{"):
                continue
            kinds = {_plainly(F_parameter(every[index])) for every in lists}
            if len(kinds) == 1:
                yield start, start + len(each.strip()), classes.filled(owner, given, kinds.pop()), 0, True, ""
    for one in re.finditer(r"(?<![=!<>+\-*/%&|^])=\s*(\{)", bare):
        left = re.before(r"(?:^|[;{}])\s*([^;{}=]+?)\s*$", bare, one.start())
        if left is None or re.search(r"\w\s+\w|>\s*\w+$", left.group(1)) and "->" not in left.group(1):
            continue
        held = classes.type_of(text[left.start(1): left.end(1)].strip(), one.start())
        if held is not None:
            yield one.start(1), shut(one.start(1)), held, 0, True, ""
    for one in re.finditer(r"(?<![\w.>])([A-Za-z_]\w*)\s*\(\s*__py2bin_in_braces\s*\(", bare):
        # `Page() : first{1, {3, 4}} {}`, as it has been said by now.
        around = F._enclosing_brace(bare, one.start())
        owner = bodies.get(around)
        if owner is None:
            continue
        if one.group(1) in classes.ours:
            # And a base: `Wide(int n) : Row{n, n} {}`.
            closing = F._closing_paren(bare, one.end() - 1)
            yield one.start(), bare.index(")", closing + 1) + 1, one.group(1), 0, True, "base"
            continue
        level = F._at_its_own_level(bare[around + 1: classes.where[owner][2] - 1])
        for said in re.finditer(r"[^;{}]+", level):
            kind = _KIND.match(re.sub(r"\b(?:private|protected|public)\s*:", " ", said.group()))
            if kind is None or "(" in said.group():
                continue
            rest = re.sub(r"\b(?:private|protected|public)\s*:", " ", said.group())[kind.end():]
            for each in F._split_arguments(rest):
                called = re.match(r"\s*([A-Za-z_]\w*)\s*((?:\[[^\]]*\]\s*)*)", each)
                if called is not None and called.group(1) == one.group(1):
                    yield one.end(), F._closing_paren(bare, one.end() - 1), kind.group(1), called.group(2).count("["), False, "()"


def _gone_through(bare: str, at: int, F) -> bool:
    """`for (Row r : {Row{1, 2}, Row{3, 4}})`."""

    around = F._enclosing_brace(bare, at)
    return around >= 0 and re.search(r"\bfor\s*\([^;{}]*[^:]:\s*$", bare[max(0, around - 200): around]) is not None


def _opening(bare: str, closing: int) -> int:
    depth = 0
    for index in range(closing, -1, -1):
        depth += (bare[index] == ")") - (bare[index] == "(")
        if not depth:
            return index
    return 0


def written_out(text: str, F) -> str:
    if "initializer_list" not in text:
        return text
    classes = _Classes(text, F)
    if not classes.ours:
        return text
    # `V x(2, 3), y{4, 5};`: the second is a declaration only once it has one
    # of its own, and read before that it took the constructor for two numbers.
    text = F._split_braced_declarators(text)
    classes = _Classes(text, F)
    wanted: "set[tuple[str, tuple[int, ...], bool]]" = set()
    for _round in range(400):
        writing = _Written(classes)
        for start, end, kind, deep, whole, lead in _sites(classes):
            if lead == "()":
                fresh, lead = writing.value(f"{{{text[start:end]}}}", kind, deep, start, whole)[1:-1], ""
            elif lead == "base":
                lead, held = "", text[text.index("(", text.index("(", start) + 1) + 1: text.rindex(")", start, end - 1)]
                fresh = writing.value(f"{kind}{{{held}}}", kind, deep, start, whole)
                if "{" in fresh.partition("(")[0]:
                    continue
            elif lead == "named" and writing.copied(text[start:end], kind, start):
                lead, fresh = "", f"({text[start + 1: end - 1].strip()})"
            else:
                fresh = writing.value(text[start:end], kind, deep, start, whole)
                if lead == "named":
                    # `Row row{3, 4};`: the name is there, so what it is given.
                    lead, fresh = "", fresh[fresh.index("("):] if not fresh.lstrip().startswith("{") else fresh
            if fresh != text[start:end]:
                if lead and _SAID not in fresh.partition(",")[0]:
                    lead = ""
                text = f"{text[:start]}{lead}{fresh}{text[end:]}"
                break
        else:
            break
        wanted |= writing.wanted
        classes = _Classes(text, F)
    in_copies = _counts_in_templates(text, classes)
    _PREPARED.clear()
    for name in classes.ours if in_copies else ():
        _PREPARED.add(name)
        if classes.lists[name].startswith("initializer_list"):
            continue
        wanted |= {
            (name, (count,), False) for count in in_copies
        }
    if _PREPARED:
        text = _members_of_their_own_type(text, classes)
    made: "set[tuple[tuple[int, ...], bool, bool]]" = set()
    for name, shape in sorted({(name, shape) for name, shape, _rows in wanted}):
        classes = _Classes(text, F)
        ends = classes.where[name][2] - 1
        held = re.sub(r"^const\s+", "", classes.lists[name])
        rows = _A_LIST.match(held) if (name, shape, True) in wanted else None
        each = rows.group(1) if rows else held
        seen = _an_object(each, classes)
        given = ", ".join(f"{'const ' if seen else ''}{each} {'&' if seen else ''}__a{index}" for index in range(sum(shape)))
        values = ", ".join(f"__a{index}" for index in range(sum(shape)))
        row = _row_named(shape, rows is not None, seen)
        made.add((shape, rows is not None, seen))
        text = (
            f"{text[:ends]} public: {name}(const {_TAG} *__said, {given}) : "
            f"{name}({row}<{each}>({values}).__all()) {{}} {text[ends:]}"
        )
    return with_rows(text, made, F)


#: The classes whose braces a copy of a template may hold, once written.
_PREPARED: "set[str]" = set()


def _counts_in_templates(text: str, classes: _Classes) -> "set[int]":
    """How many values the braces of a template's own types have.

    `T{a, b}` is a list for one `T` and two numbers for another, which is
    known once the copy is written; see `in_copies`.
    """

    F, bare = classes.F, classes.bare
    out: "set[int]" = set()
    for head in re.finditer(r"\btemplate\s*<", bare):
        shut = F._closing_angle(bare, head.end() - 1)
        if shut < 0:
            continue
        opens = re.compile(r"[{;]").search(bare, shut)
        if opens is None or opens.group() == ";":
            continue
        named = re.findall(r"\b(?:typename|class)\s*(?:\.\.\.)?\s*([A-Za-z_]\w*)", bare[head.end(): shut])
        ends = F._matching(bare, opens.start())
        within = bare[opens.start(): ends]
        if not named or head.start() and any(
            classes.where[one][1] <= head.start() < classes.where[one][2] for one in classes.shipped if one in classes.where
        ):
            continue
        if any(
            re.fullmatch(rf".*\b(?:class|struct)\s+{re.escape(one)}\b.*", bare[shut: opens.start()], re.S)
            for one in classes.shipped
        ):
            continue
        for one in re.finditer(
            rf"(?<![\w.])(?:{'|'.join(map(re.escape, named))})\s*(?:[A-Za-z_]\w*\s*(?:=\s*)?)?(\{{)|\b(?:return|[A-Za-z_]\w*\s*=?)\s*(\{{)", within
        ):
            at = opens.start() + (one.start(1) if one.group(1) else one.start(2))
            held = text[at + 1: F._matching(bare, at) - 1]
            if ";" in F._without_literals(held) or not held.strip():
                continue
            values = F._split_arguments(held)
            out |= set(range(1, 9)) if "..." in held else {len(values)} if len(values) < 9 else set()
        for one in re.finditer(r"\b__py2bin_in_braces\s*\(", within):
            at = opens.start() + one.end()
            held = text[at: F._closing_paren(bare, at - 1)]
            values = F._split_arguments(held) if held.strip() else []
            out |= set(range(1, 9)) if "..." in held else {len(values)} if 0 < len(values) < 9 else set()
    return out


def _members_of_their_own_type(text: str, classes: _Classes) -> str:
    """`Box() : w{4, 5} {}` as `w(T{4, 5})`, where `w` is a `T` of the template:
    which constructor the braces are for is asked of each copy."""

    F, bare = classes.F, classes.bare
    edits = []
    for one in re.finditer(r"(?<![\w.>])([A-Za-z_]\w*)\s*\(\s*(__py2bin_in_braces\s*\()", bare):
        around = F._enclosing_brace(bare, one.start())
        owner = next((name for name, where in classes.where.items() if where[1] - 1 == around), None)
        if owner is None or not classes.takes[owner]:
            continue
        shut = F._closing_paren(bare, one.end() - 1)
        level = F._at_its_own_level(bare[around + 1: classes.where[owner][2] - 1])
        kind = re.search(
            rf"(?:^|[;:}}])\s*({'|'.join(map(re.escape, classes.takes[owner]))})\s+{re.escape(one.group(1))}\s*[;={{]", level
        )
        if kind is not None and bare[one.end(): shut].strip():
            edits.append((one.start(2), shut + 1, f"{kind.group(1)}{{{text[one.end(): shut]}}}"))
    for start, end, written in reversed(edits):
        text = text[:start] + written + text[end:]
    return text


def in_copies(text: str, F) -> str:
    """What the braces in the copies of templates are for, now that they are."""

    if not _PREPARED:
        return text
    for _round in range(400):
        classes = _Classes(text, F)
        classes.ours = {
            one for one in classes.ours if one in _PREPARED or one.split("__")[0] in _PREPARED
        }
        writing = _Written(classes)
        for start, end, kind, deep, whole, lead in _sites(classes):
            if lead in ("()", "base") or lead == "named" and writing.copied(text[start:end], kind, start):
                continue
            fresh = writing.value(text[start:end], kind, deep, start, whole or lead == "named")
            if fresh == text[start:end]:
                continue
            for name, shape, _nested in writing.wanted:
                if re.search(rf"\b{re.escape(name)}\s*\(\s*const\s+{_TAG}\s*\*\s*\w+(?:\s*,[^(),]*){{{sum(shape)}}}\)", classes.bare) is None:
                    raise F.CppTranslationError(
                        "<c++>", F._line_of(text, start),
                        f"`{text[start:end]}` in a template makes a {name} from a list of "
                        f"{sum(shape)}, and py2bin has no constructor for that there. "
                        f"Write it outside the template, or name a list and hand that over",
                    )
            if lead == "named" and not fresh.lstrip().startswith("{"):
                fresh = fresh[fresh.index("("):]
            elif lead == "= " and _SAID in fresh.partition(",")[0]:
                fresh = f"= {fresh}"
            text = f"{text[:start]}{fresh}{text[end:]}"
            break
        else:
            return text
    return text


def _an_object(kind: str, classes: _Classes) -> bool:
    """Whether a value of the type is an object, which a copy is made of."""

    return "*" not in kind and classes.apart(kind)[0] in classes.where


def _row_named(shape: "tuple[int, ...]", nested: bool, seen: bool) -> str:
    return f"{_ROW}{'of_' if nested else ''}{'seen_' if seen else ''}{'x'.join(map(str, shape))}"


def with_rows(text: str, made: "set[tuple[tuple[int, ...], bool, bool]]", F, late: bool = False) -> str:
    """The text with what each of those rows is, once.

    `late` is once a constructor's `: a(b)` has been put in its body."""

    written = " ".join(
        _row(*each) for each in sorted(made) if f"struct {_row_named(*each)} {{" not in text
    )
    if not written:
        return text
    if late:
        written = F._rewrite_initialiser_lists(written)
    bare = F._without_literals(text)
    head = next(one for one in F._CLASS_HEAD.finditer(bare) if one.group(2) == "initializer_list")
    at = bare.index(";", F._matching(bare, head.end() - 1) - 1) + 1
    tag = "" if f"struct {_TAG} {{" in text else f"struct {_TAG} {{ int none; }}; "
    return f"{text[:at]} {tag}{written}{text[at:]}"


def in_a_choice(bare: str, start: int, at: int) -> bool:
    """Whether what is at `at` is not made once, ahead of its statement: in an
    arm of a choice, after an `&&`, in an `else`, or where a loop asks again."""

    if re.match(r"\s*(?:while|else|do)\b", bare[start:at]):
        return True
    depth = 0
    for index in range(start - 1, max(-1, start - 2000), -1):
        one = bare[index]
        if one in "{}":
            break
        depth += (one == ")") - (one == "(")
        if depth < 0:
            # After the first `;` of a `for`.
            return re.search(r"\bfor\s*$", bare[max(0, index - 20): index]) is not None
    open_ones = [False]
    for index in range(start, at):
        one = bare[index]
        if one in "([{":
            open_ones.append(False)
        elif one in ")]}" and len(open_ones) > 1:
            open_ones.pop()
        elif one == "?" or bare[index: index + 2] in ("&&", "||"):
            open_ones[-1] = True
        elif one == ";":
            open_ones[-1] = False
    return any(open_ones)


def as_a_row(element: str, values: "list[str]", text: str, F) -> "tuple[str, tuple] | None":
    """A list where it is asked for, and the row that is made for it there."""

    classes = _Classes(text, F)
    rows = re.fullmatch(r"initializer_list\s*<\s*(.+?)\s*>", element)
    shape: "tuple[int, ...]" = (len(values),)
    if rows is not None:
        written = _Written(classes)
        each = [written.row(one) for one in values]
        if None in each:
            return None
        shape, values, element = tuple(len(one) for one in each), [one for row in each for one in row], rows.group(1)
    seen = _an_object(element, classes)
    made = (shape, rows is not None, seen)
    return f"{_row_named(*made)}<{element}>({', '.join(values)}).__all()", made


def _row(shape: "tuple[int, ...]", nested: bool, seen: bool) -> str:
    """Values side by side, and the list that views them."""

    name = _row_named(shape, nested, seen)
    count = sum(shape)
    members = "".join(f"T a{index}; " for index in range(count))
    given = ", ".join(f"{'const T &' if seen else 'T '}__b{index}" for index in range(count))
    begun = ", ".join(f"a{index}(__b{index})" for index in range(count))
    if not nested:
        answer = f"initializer_list<T> __all() {{ return initializer_list<T>(&a0, {count}); }}"
        return f"template<class T> struct {name} {{ {members}{name}({given}) : {begun} {{}} {answer} }};"
    upto = 0
    for index, each in enumerate(shape):
        members += f"initializer_list<T> r{index}; "
        begun += f", r{index}(&a{upto}, {each})"
        upto += each
    answer = (
        f"initializer_list<initializer_list<T>> __all() {{ return "
        f"initializer_list<initializer_list<T>>(&r0, {len(shape)}); }}"
    )
    return f"template<class T> struct {name} {{ {members}{name}({given}) : {begun} {{}} {answer} }};"
