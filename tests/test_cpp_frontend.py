"""A subset of C++ translated into C, the way the first C++ compiler did it.

py2bin has a C compiler and no C++ one, and writing a second compiler is a
project of its own. Translating is not: a class is a struct, a member function
is a free function whose first parameter is the object, and a constructor
initialises one in place. Everything downstream sees C.

The subset is small and stated, and what falls outside it is refused by name
rather than mistranslated into C that fails somewhere the author never wrote.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from py2bin.c_frontend import CCompileError
from py2bin.c_native import compile_c_native
from py2bin.cpp_frontend import (
    CppTranslationError,
    inline_local_includes,
    is_cpp,
    translate,
    translate_unity,
)


def with_headers(source: str) -> str:
    """Translate source that includes one of py2bin's own C++ headers.

    `translate` is handed text that already has its includes resolved;
    `inline_local_includes` is what resolves them, and what supplies
    <vector>, <algorithm> and the rest. A test that calls `translate`
    directly on a file with `#include <algorithm>` is testing neither.
    """

    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "t.cpp"
        path.write_text(source, encoding="utf-8")
        return translate(
            inline_local_includes(path, [], set(), set()), str(path)
        )


_VEC = """#include <stdio.h>
class Vec {
public:
    int x;
    int y;
    Vec(int a, int b) { x = a; y = b; }
    int sum() { return x + y; }
    int scaled(int k);
};
int Vec::scaled(int k) { return sum() * k; }
int main(void) {
    Vec v(3, 4);
    printf("%d %d %d\\n", v.x, v.sum(), v.scaled(2));
    return 0;
}
"""


class Reading(unittest.TestCase):
    def test_the_variable_a_range_for_declares(self) -> None:
        # `for (char c : text)` declares `c` with a `:`. Passed over, the type
        # read for it was another `c` in the unit - here a `const char *` -
        # and an overload chosen by it was the wrong one.
        from py2bin.cpp_frontend import _deduced_type

        unit = (
            "static const char *c = \"elsewhere\";\n"
            "void run(const string &text) {\n"
            "    for (char c : text) {\n"
            "        use(c);\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_deduced_type("c", unit, unit.index("use(")), "char")

    def test_a_conditionals_colon_is_not_a_range_for(self) -> None:
        # A `:` after a name is a range-for's only where a type stands before
        # the name. `ok ? count : 0` has none, so `count` is still the `long`
        # declared above it.
        from py2bin.cpp_frontend import _deduced_type

        unit = "long count = 4;\nint run(bool ok) { return use(ok ? count : 0); }\n"
        self.assertEqual(_deduced_type("count", unit, unit.index("use(")), "long")

    def test_a_declaration_after_a_lifted_block_is_still_seen(self) -> None:
        # A block is lifted out of the body it sits in and stands as a mark
        # between two NULs while the body around it is rewritten. The reader
        # that types a name asks where the statement began, and it read that
        # mark as an ordinary word - a word that does not lead a type - so a
        # declaration written after an `if (...) { ... }` was invisible, and
        # the name was then typed by whatever some *other* function declared
        # under the same name. In a one-file probe that is almost always the
        # right answer by luck; in a program of four files it is not.
        from py2bin.cpp_frontend import _BLOCK_MARK, _deduced_type

        body = (
            "{\n    if (plain[0] != kAuthenticationPacket) "
            + (_BLOCK_MARK % 0)
            + "\n    const string message(plain.begin() + 1, plain.end());\n"
        )
        self.assertEqual(_deduced_type("message", body), "const string")

    def test_a_declaration_after_a_closing_brace_is_still_seen(self) -> None:
        # The same shape with the block written out, which has always worked
        # and is what says the fix above is about the mark and nothing else.
        from py2bin.cpp_frontend import _deduced_type

        body = (
            "{\n    if (plain[0] != kAuthenticationPacket) { return; }\n"
            "    const string message(plain.begin() + 1, plain.end());\n"
        )
        self.assertEqual(_deduced_type("message", body), "const string")

    def test_a_name_a_brace_declares_is_read_over_a_further_parameter(self) -> None:
        # `array<uint8_t, 16> tag{};` declares `tag` as surely as any other
        # form does, and the reader passed over it: the only declaration it
        # could see was the `const string &tag` of another function, so
        # `tag.begin()` answered `char *` and the range `insert` written for
        # it was the one taking characters.
        from py2bin.cpp_frontend import _deduced_type

        unit = (
            "static void report(const string &tag) { puts(tag.c_str()); }\n"
            "static void framed(void) {\n"
            "    array__uint8_t_16 tag{};\n"
            "    use(tag.begin());\n"
            "}\n"
        )
        self.assertEqual(
            _deduced_type("tag", unit, unit.index("use(")), "array__uint8_t_16"
        )

    def test_a_block_does_not_name_a_temporary_an_outer_scope_used(self) -> None:
        # Every counter starts at one again for a block, so the name a block
        # gives an object of its own may be the name the function around it
        # gave a different one. In C that is shadowing and harmless - except
        # that the enclosing scope's destructors are written *inside* the
        # block, at each `return`, and there the name means the block's
        # object: a vector was taken apart by a destructor holding a string.
        from py2bin.cpp_frontend import _numbers_taken

        outer = (
            "struct vector__uint8_t __py2bin_value_1;"
            " struct string __py2bin_value_3;"
            " struct path __py2bin_temp_2;"
        )
        self.assertEqual(
            _numbers_taken(outer, {}),
            {"__py2bin_value_": 3, "__py2bin_temp_": 2},
        )

    def test_the_numbers_a_scope_took_are_added_to_what_it_was_given(self) -> None:
        # Handed down from scope to scope, so a block three deep avoids the
        # names of all three above it and not only its parent's.
        from py2bin.cpp_frontend import _numbers_taken

        taken = {"__py2bin_value_": 5}
        self.assertEqual(
            _numbers_taken("struct string __py2bin_value_2;", taken),
            {"__py2bin_value_": 5},
        )


class WhereAConditionalArgumentMayBeLifted(unittest.TestCase):
    """Where `f(c ? "text" : name)` may be written as an `if` ahead of it.

    Lifting the conditional out evaluates its condition when the statement is
    reached. That is right only where C++ would have evaluated the call
    anyway - and the check for that had read every colon as a label and every
    keyword as a braceless body, so a second conditional argument after a
    first, or a call in an `if`'s own condition, was never lifted.
    """

    def _held(self, statement: str) -> "int | None":
        from py2bin.cpp_frontend import _statement_holding, _without_literals

        text = "void run() {\n    " + statement + "\n}\n"
        bare = _without_literals(text)
        at = bare.rindex("?")
        # The start of the argument the last `?` stands in: after its comma
        # or its call's parenthesis.
        comma = max(bare.rfind(",", 0, at), bare.rfind("(", 0, at))
        return _statement_holding(bare, comma + 1)

    def test_a_second_conditional_argument_after_a_first(self) -> None:
        self.assertIsNotNone(
            self._held('int a = f(ok ? "a" : "b", ok ? "c" : name);')
        )

    def test_a_call_in_an_ifs_own_condition(self) -> None:
        self.assertIsNotNone(
            self._held('if (!f(ok ? "a" : "b", ok ? "c" : name)) { stop(); }')
        )

    def test_a_call_in_a_switchs_own_condition(self) -> None:
        self.assertIsNotNone(self._held('switch (f(ok ? "c" : name)) { }'))

    def test_a_braceless_if_body_is_refused(self) -> None:
        self.assertIsNone(self._held('if (x) f(ok ? "c" : name);'))

    def test_an_operand_of_a_short_circuit_is_refused(self) -> None:
        self.assertIsNone(self._held('bool b = x && f(ok ? "c" : name);'))
        self.assertIsNone(self._held('if (x || f(ok ? "c" : name)) { }'))

    def test_an_arm_of_an_enclosing_conditional_is_refused(self) -> None:
        self.assertIsNone(self._held('int v = x ? f(ok ? "c" : name) : 0;'))

    def test_a_loop_condition_is_refused(self) -> None:
        self.assertIsNone(self._held('while (f(ok ? "c" : name)) { }'))

    def test_a_label_and_a_case_are_refused(self) -> None:
        self.assertIsNone(self._held('again: f(ok ? "c" : name);'))
        self.assertIsNone(self._held('case 1: f(ok ? "c" : name);'))

    def test_an_else_is_refused(self) -> None:
        self.assertIsNone(self._held('else f(ok ? "c" : name);'))


class Translating(unittest.TestCase):
    def test_a_members_value_is_prepared_before_the_member_is_built(self) -> None:
        # `macID_(computerID())`: the temporary a by-value return needs is
        # written in front of that initialiser, and the initialisers are then
        # moved to the top of the body. The temporary has to move with its
        # own entry - left behind, it was declared after the assignment that
        # reads it.
        import tempfile
        from py2bin.cpp_frontend import translate_unity

        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / "member_value.cpp"
            entry.write_text(
                "#include <string>\n"
                "static std::string computerID() { return \"id\"; }\n"
                "class T {\n"
                "public:\n"
                "    T() : before_(), macID_(computerID()) {}\n"
                "private:\n"
                "    std::string before_;\n"
                "    std::string macID_;\n"
                "    std::string after_;\n"
                "};\n",
                encoding="utf-8",
            )
            out = translate_unity((entry,), (), "darwin-arm64")
        head = out.index("T__ctor(struct T *this")
        body = out[head: out.index("}", out.index("{", head))]
        declared = body.find("__py2bin_value_1;")
        # A member built as a copy of a value is built by
        # `__py2bin_copy_into`, which makes the copy C++ makes.
        used = body.find("__py2bin_copy_into(&this->macID_")
        self.assertGreaterEqual(declared, 0, body)
        self.assertGreaterEqual(used, 0, body)
        self.assertLess(declared, used, body)

    def test_a_static_member_used_in_a_stream_is_not_given_this(self) -> None:
        # A bare call to one of the class's own members means `this->` -
        # except a static one, which is never given the object. Named with a
        # receiver because its answer was written into a stream, it was handed
        # `this` as well as the space its answer goes into. Through the whole
        # translation, headers included: without the stream's own class in
        # the text the call is never recognised as feeding one.
        import tempfile
        from py2bin.cpp_frontend import translate_unity

        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / "static_member.cpp"
            entry.write_text(
                "#include <sstream>\n#include <string>\n"
                "class S {\n"
                "public:\n"
                "    void send(const std::string &v);\n"
                "private:\n"
                "    static std::string quoted(const std::string &value);\n"
                "};\n"
                "std::string S::quoted(const std::string &value) { return value; }\n"
                "void S::send(const std::string &v) {\n"
                "    std::ostringstream out;\n"
                "    out << quoted(v) << \"!\";\n"
                "}\n",
                encoding="utf-8",
            )
            out = translate_unity((entry,), (), "darwin-arm64")
        self.assertRegex(out, r"S__quoted\(")
        self.assertNotRegex(out, r"S__quoted\(\s*this\b")

    def test_an_assignment_through_a_reference_member_writes_what_it_names(
        self,
    ) -> None:
        # A reference member is held as a pointer, and every use outside the
        # constructor goes through it - an assignment most of all, since C++
        # never re-seats a reference. Left out, `count = v;` stored an int
        # into the pointer.
        source = (
            "struct Counter {\n"
            "    int &count;\n"
            "    explicit Counter(int &c) : count(c) {}\n"
            "    void set(int v) { count = v; }\n"
            "};\n"
        )
        out = translate(source, "counter.cpp")
        self.assertRegex(out, r"\(\*this->count\)\s*=\s*v")

    def test_a_derived_pointer_is_cast_for_a_call_through_a_table(self) -> None:
        # A virtual call is written as a cast through the object's table, and
        # the pass that casts a derived pointer for a base parameter looks a
        # call up by name - which this one does not have. The cast in front of
        # the call is the one place the parameter's type is written.
        source = (
            "struct IBase { virtual int take(int n) = 0; };\n"
            "struct IDerived : IBase { virtual int more() = 0; };\n"
            "struct IUser { virtual int use(IBase *b) = 0; };\n"
            "int run(IUser *user, IDerived *derived) {\n"
            "    return user->use(derived);\n"
            "}\n"
        )
        out = translate(source, "table.cpp")
        self.assertIn("(struct IBase *)(derived)", out)

    def test_a_class_becomes_a_struct_and_free_functions(self) -> None:
        out = translate(_VEC, "vec.cpp")
        self.assertIn("struct Vec {", out)
        self.assertIn("static void Vec__ctor(struct Vec *this, int a, int b)", out)
        self.assertIn("static int Vec__sum(struct Vec *this)", out)
        self.assertNotIn("class Vec", out)

    def test_a_member_name_is_reached_through_this(self) -> None:
        out = translate(_VEC, "vec.cpp")
        self.assertIn("this->x = a", out)
        self.assertIn("return this->x + this->y", out)

    def test_a_bare_method_call_passes_the_object(self) -> None:
        # `sum()` inside a member is a call on `this`, and C has no such thing.
        self.assertIn("Vec__sum(this)", translate(_VEC, "vec.cpp"))

    def test_a_call_with_no_arguments_gets_no_comma(self) -> None:
        # `Vec__sum(&v, )` is not C, and a replacement string cannot see
        # whether an argument follows.
        out = translate(_VEC, "vec.cpp")
        self.assertIn("Vec__sum(&v)", out)
        self.assertNotIn(", )", out)

    def test_a_declaration_runs_the_constructor(self) -> None:
        out = translate(_VEC, "vec.cpp")
        self.assertIn("struct Vec v; Vec__ctor(&v, 3, 4);", out)

    def test_directives_stay_above_the_code(self) -> None:
        # A method that calls printf needs <stdio.h> declared before it, not
        # wherever the author happened to write the include.
        out = translate(_VEC, "vec.cpp")
        self.assertLess(out.index("#include <stdio.h>"), out.index("struct Vec"))


class Inheriting(unittest.TestCase):
    # Shape has a constructor taking nothing on purpose: a base whose only
    # constructor takes arguments needs an initialiser list, which C++ demands
    # and this subset does not read - so it is refused, and the fixture stays
    # inside what is actually accepted.
    _SHAPE = """class Shape {
public:
    int w;
    Shape() { w = 0; }
    int width() { return w; }
};
class Box : public Shape {
public:
    int h;
    Box(int a, int b) { w = a; h = b; }
    int area() { return width() * h; }
};
int main(void) { Box b(3, 4); return b.area(); }
"""

    def test_the_base_is_embedded_first(self) -> None:
        # First, so a pointer to the derived object is a pointer to the base.
        out = translate(self._SHAPE, "s.cpp")
        self.assertIn("struct Box {\n    struct Shape __base;", out)

    def test_an_inherited_member_resolves_through_the_base(self) -> None:
        self.assertIn("this->__base.w = a", translate(self._SHAPE, "s.cpp"))

    def test_an_inherited_method_is_called_on_the_base(self) -> None:
        out = translate(self._SHAPE, "s.cpp")
        self.assertIn("Shape__width(&this->__base)", out)
        self.assertIn("Box__area(&b)", out)


class Destructors(unittest.TestCase):
    _WITH = """class R {
public:
    int n;
    R() { n = 1; }
    ~R() { n = 0; }
};
int main(void) { R r; return 0; }
"""

    def test_it_runs_before_a_return_not_after_it(self) -> None:
        """Put only at the closing brace, it sat after `return 0;`.

        Which is worse than not writing a destructor at all: the code says it
        cleans up and never does.
        """

        out = translate(self._WITH, "r.cpp")
        self.assertIn("R__dtor(&r); return 0;", out)

    def test_returning_the_object_being_destroyed_is_refused(self) -> None:
        source = self._WITH.replace("return 0;", "return r.n;")
        with self.assertRaisesRegex(CppTranslationError, "has a destructor"):
            translate(source, "r.cpp")


class Refusals(unittest.TestCase):
    def _refused(self, source: str) -> str:
        with self.assertRaises(CppTranslationError) as caught:
            translate(source, "t.cpp")
        return str(caught.exception)

    def test_nothing_is_on_the_list_any_more(self) -> None:
        """The list was how the subset said what it was not.

        Every entry that was on it - templates, virtual functions, the heap,
        exceptions, the standard library - is something it does now. It is
        kept empty rather than deleted because a construct found unhandled
        belongs back on it: a refusal that names the feature is a better
        message than whatever the C compiler makes of the wreckage.
        """

        from py2bin.cpp_frontend import _REFUSED

        self.assertEqual(_REFUSED, ())

    def test_a_word_containing_one_is_not_one(self) -> None:
        # `newest` is not `new`, and a refusal on it would be nonsense.
        out = translate(
            "class A{public: int newest;\n A(){ newest = 1; }};\n"
            "int main(void){ A a; return a.newest; }",
            "t.cpp",
        )
        self.assertIn("this->newest = 1", out)

    def test_the_pragma_operator_is_left_for_the_preprocessor(self) -> None:
        """`_Pragma` is a directive in disguise, not C++ this translates.

        The preprocessor runs after this and reads it. What matters here is
        that nothing on the way past rewrites it, because the string it
        carries is a directive and not an expression.
        """

        out = translate(
            '#define HINT(x) _Pragma(#x)\nHINT(acme unroll)\n'
            '_Pragma("acme hint")\nint main(void){ return 0; }\n',
            "t.cpp",
        )
        self.assertIn('_Pragma(#x)', out)
        self.assertIn('_Pragma("acme hint")', out)


class MacrosBeforeThePreprocessor(unittest.TestCase):
    """A class written with `#define`s, translated in front of them.

    This stage runs before the preprocessor, so a base, a member's type or a
    whole member spelled with a macro is still the macro's own name when the
    classes are taken apart. Read as ordinary words some of them went quietly
    wrong: a name standing where a member goes was swallowed into the return
    type of the method after it and the members it declares left the struct,
    which is a `sizeof` that runs and answers wrongly. What each directive
    says is read off the directive itself here, and where that cannot settle
    it - a macro taking arguments, or written two ways - it is refused by
    name.
    """

    def _refused(self, source: str) -> str:
        with self.assertRaises(CppTranslationError) as caught:
            translate(source, "t.cpp")
        return str(caught.exception)

    def test_members_declared_by_a_macro_stay_in_the_struct(self) -> None:
        out = translate(
            "#define FIELDS int a; int b;\n"
            "struct P { FIELDS int get() { return a + b; } };\n"
            "int main(void){ P p; p.a = 1; p.b = 2; return p.get(); }\n",
            "t.cpp",
        )
        self.assertIn("int a;", out)
        self.assertIn("int b;", out)
        self.assertIn("this->a + this->b", out)

    def test_a_macro_standing_for_virtual_still_gets_a_slot(self) -> None:
        out = translate(
            "#define VIRT virtual\n"
            "struct Base { virtual ~Base() {} VIRT int who() { return 1; } };\n"
            "struct Derived : Base { int who() { return 2; } };\n"
            "int main(void){ Derived d; Base *p = &d; return p->who(); }\n",
            "t.cpp",
        )
        self.assertIn("Derived__who", out)
        self.assertIn("(void *)Derived__who", out)

    def test_a_base_named_by_a_macro_is_the_class_it_names(self) -> None:
        out = translate(
            "#define BASE Animal\n"
            "struct Animal { int legs; Animal() { legs = 4; } };\n"
            "struct Dog : BASE { int b; Dog() { b = 9; } };\n"
            "int main(void){ Dog d; return d.legs + d.b; }\n",
            "t.cpp",
        )
        self.assertIn("struct Animal __base;", out)

    def test_a_member_typed_by_a_macro_is_constructed(self) -> None:
        out = translate(
            "#define ELEM Res\n"
            "struct Res { int v; Res() { v = 5; } };\n"
            "struct Box { ELEM r; int peek() { return r.v; } };\n"
            "int main(void){ Box b; return b.peek(); }\n",
            "t.cpp",
        )
        self.assertIn("Res r;", out)
        self.assertIn("Res__ctor(&this->r)", out)

    def test_a_method_a_macro_names_is_a_method(self) -> None:
        out = translate(
            "#define GETTER int get() { return v; }\n"
            "struct P { int v; GETTER };\n"
            "int main(void){ P p; p.v = 5; return p.get(); }\n",
            "t.cpp",
        )
        self.assertIn("P__get", out)

    def test_an_array_bound_is_left_for_the_preprocessor(self) -> None:
        # Nothing here needs to know what `N` is: the bound decides the
        # layout, and the layout is settled by the C compiler, which reads
        # this after the preprocessor has.
        out = translate(
            "#define N 4\n"
            "struct P { int a[N]; int first() { return a[0]; } };\n"
            "int main(void){ P p; p.a[0] = 1; return p.first(); }\n",
            "t.cpp",
        )
        self.assertIn("int a[N];", out)

    def test_a_macro_taking_arguments_where_a_member_goes(self) -> None:
        said = self._refused(
            "#define PTR(T) T *\n"
            "struct P { PTR(int) q; int got() { return q != 0; } };\n"
            "int main(void){ P p; return p.got(); }\n"
        )
        self.assertIn("PTR", said)
        self.assertIn("before it runs the preprocessor", said)

    def test_a_macro_written_two_ways_where_a_member_goes(self) -> None:
        said = self._refused(
            "#ifdef WIDE\n#define ELEM long\n#else\n#define ELEM int\n#endif\n"
            "struct P { ELEM v; int got() { return v; } };\n"
            "int main(void){ P p; p.v = 1; return p.got(); }\n"
        )
        self.assertIn("ELEM", said)

    def test_a_class_named_by_a_macro(self) -> None:
        said = self._refused(
            "#define CLS Foo\n"
            "class CLS { public: int v; CLS() { v = 3; } int get() { return v; } };\n"
            "int main(void){ Foo f; return f.get(); }\n"
        )
        self.assertIn("CLS", said)

    def test_a_macro_between_the_keyword_and_the_body(self) -> None:
        said = self._refused(
            "#define EXPORTED\n"
            "struct Animal { int a; Animal() { a = 7; } };\n"
            "struct EXPORTED Dog : public Animal { int b; Dog() { b = 9; } };\n"
            "int main(void){ Dog d; return d.a + d.b; }\n"
        )
        self.assertIn("EXPORTED", said)


class ClassesChosenByACondition(unittest.TestCase):
    """A class body is lifted out before the directives around it are read.

    So an `#ifdef`/`#else` picking between two definitions of one class
    handed both to the emitter, and the C compiler below reported a mangled
    name nobody wrote. Half of this a reader can settle: what is inside an
    `#if 0` is not part of the program, so those arms are emptied before
    anything reads them. The other half - which arm an `#ifdef` takes - is
    the preprocessor's answer and the preprocessor runs after this stage, so
    it is refused by name and the refusal says which `#if` did the choosing.
    """

    def _refused(self, source: str) -> str:
        with self.assertRaises(CppTranslationError) as caught:
            translate(source, "t.cpp")
        return str(caught.exception)

    def test_two_definitions_under_one_ifdef_name_the_conditional(self) -> None:
        said = self._refused(
            "#ifdef PICK_BIG\n"
            "struct Thing { int value() { return 100; } };\n"
            "#else\n"
            "struct Thing { int value() { return 1; } };\n"
            "#endif\n"
            "int main(void){ Thing t; return t.value(); }\n"
        )
        self.assertIn("#ifdef PICK_BIG", said)
        self.assertIn("struct Thing is defined twice", said)
        # The old message blamed the name py2bin made up for the method.
        self.assertNotIn("Thing__value", said)

    def test_a_plain_struct_chosen_by_a_condition_is_named_too(self) -> None:
        """No methods, so nothing is mangled - but two bodies is still two."""

        said = self._refused(
            "#ifdef WIDE\n"
            "struct Pt { int x; int y; int z; };\n"
            "#else\n"
            "struct Pt { int x; int y; };\n"
            "#endif\n"
            "int main(void){ Pt p; p.x = 1; return p.x; }\n"
        )
        self.assertIn("#ifdef WIDE", said)
        self.assertIn("struct Pt is defined twice", said)

    def test_two_definitions_with_no_conditional_are_left_to_the_c(self) -> None:
        """Not this refusal's business: the C below reports both of them.

        The refusal is scoped to the shape a conditional makes, which is the
        one whose message pointed at the wrong thing. A class simply written
        twice is a program with two of the same class in it however it is
        read, and taking that diagnostic over here would be widening a
        refusal for no gain.
        """

        out = translate(
            "struct Thing { int value() { return 100; } };\n"
            "struct Thing { int value() { return 1; } };\n"
            "int main(void){ Thing t; return t.value(); }\n",
            "t.cpp",
        )
        self.assertEqual(out.count("static int Thing__value"), 2)

    def test_a_class_inside_if_zero_is_not_there_at_all(self) -> None:
        out = translate(
            "#if 0\n"
            "struct Thing { int value() { return 7; } };\n"
            "#endif\n"
            "struct Thing { int value() { return 42; } };\n"
            "int main(void){ Thing t; return t.value(); }\n",
            "t.cpp",
        )
        self.assertEqual(out.count("Thing__value"), 2)   # defined, and called
        self.assertIn("return 42", out)
        self.assertNotIn("return 7", out)

    def test_the_arm_an_if_zero_leaves_live_is_the_one_emitted(self) -> None:
        out = translate(
            "#if 0\nstruct T { int v() { return 7; } };\n"
            "#else\nstruct T { int v() { return 8; } };\n#endif\n"
            "#if 1\nstruct U { int v() { return 9; } };\n"
            "#else\nstruct U { int v() { return 10; } };\n#endif\n"
            "int main(void){ T t; U u; return t.v() + u.v(); }\n",
            "t.cpp",
        )
        self.assertIn("return 8", out)
        self.assertIn("return 9", out)
        self.assertNotIn("return 7", out)
        self.assertNotIn("return 10", out)

    def test_an_elif_after_a_dead_arm_is_read_on_its_own(self) -> None:
        out = translate(
            "#if 0\nstruct T { int v() { return 1; } };\n"
            "#elif 1\nstruct T { int v() { return 2; } };\n"
            "#else\nstruct T { int v() { return 3; } };\n#endif\n"
            "int main(void){ T t; return t.v(); }\n",
            "t.cpp",
        )
        self.assertIn("return 2", out)
        self.assertNotIn("return 1", out)
        self.assertNotIn("return 3", out)

    def test_a_conditional_buried_in_a_dead_arm_is_never_asked(self) -> None:
        """The pair inside an `#if 0` would be refused if it were read."""

        out = translate(
            "#if 0\n"
            "#ifdef WHATEVER\nstruct B { int v() { return 1; } };\n"
            "#else\nstruct B { int v() { return 2; } };\n#endif\n"
            "#endif\n"
            "struct Live { int v() { return 3; } };\n"
            "int main(void){ Live l; return l.v(); }\n",
            "t.cpp",
        )
        self.assertNotIn("B__v", out)
        self.assertIn("Live__v", out)

    def test_a_condition_naming_anything_is_left_alone(self) -> None:
        """Only a number is readable here. `#if VERSION > 2` is not.

        Answering one this stage cannot see the macros for would pick a
        branch here that a real build picks differently, silently - both
        branches being real code that builds either way.
        """

        out = translate(
            "#define VERSION 3\n"
            "#if VERSION > 2\nstruct T { int v() { return 5; } };\n#endif\n"
            "int main(void){ T t; return t.v(); }\n",
            "t.cpp",
        )
        self.assertIn("return 5", out)

    def test_a_member_chosen_by_a_condition_is_refused_by_name(self) -> None:
        """Which members a class has is what says how big it is."""

        said = self._refused(
            "struct Box {\n int a;\n#ifdef WITH_EXTRA\n int b;\n#endif\n"
            " int total() { return a; }\n};\n"
            "int main(void){ Box b; b.a = 1; return b.total(); }\n"
        )
        self.assertIn("#ifdef WITH_EXTRA", said)
        self.assertIn("Box declares a member under", said)

    def test_an_indented_directive_in_a_class_body_is_refused_by_the_same_name(self) -> None:
        """C lets blanks stand before the `#`, and most editors put them there.

        The refusal was anchored to the start of a line, so `    #ifdef`
        slipped past it, was swallowed into the member after it, and died in
        the C stage as `#ifdef takes one macro name` on a line nobody wrote.
        """

        said = self._refused(
            "struct Box {\n    int a;\n    #ifdef WITH_EXTRA\n    int b;\n"
            "    #endif\n    int total() { return a + 1; }\n};\n"
            "int main(void){ Box b; b.a = 5; return b.total(); }\n"
        )
        self.assertIn("#ifdef WITH_EXTRA", said)
        self.assertIn("Box declares a member under", said)
        self.assertNotIn("takes one macro name", said)

    def test_any_other_directive_where_a_member_goes_is_named_too(self) -> None:
        """A `#define` between two members is not part of either.

        Read as one it reached the C compiler in the middle of a declaration,
        which reported a `#` that means nothing in C - true, and no help.
        """

        said = self._refused(
            "struct Box {\n    int a;\n    #define EXTRA 1\n"
            "    int total() { return a + EXTRA; }\n};\n"
            "int main(void){ Box b; b.a = 5; return b.total(); }\n"
        )
        self.assertIn("Box holds `#define EXTRA 1` where a member goes", said)

    def test_a_directive_in_a_method_body_is_left_to_the_preprocessor(self) -> None:
        """The refusal is about where a member goes, and a body is not that."""

        out = translate(
            "struct T {\n int v() {\n    #define ANSWER 6\n"
            "    return ANSWER;\n }\n};\n"
            "int main(void){ T t; return t.v(); }\n",
            "t.cpp",
        )
        self.assertIn("#define ANSWER 6", out)

    def test_an_if_zero_inside_a_class_body_leaves_nothing_behind(self) -> None:
        """Every arm readable, so the `#if` and its `#endif` go too.

        Left standing, the `#endif` sat where a member goes: the directive
        was swallowed into the declaration after it and the emitted C had
        `static #endif int S__live(...)` in it.
        """

        out = translate(
            "struct S {\n int a;\n#if 0\n int dead;\n"
            " int gone() { return dead; }\n#endif\n"
            " int live() { return a + 1; }\n};\n"
            "int main(void){ S s; s.a = 4; return s.live(); }\n",
            "t.cpp",
        )
        self.assertNotIn("#if", out)
        self.assertNotIn("#endif", out)
        self.assertNotIn("S__gone", out)
        self.assertIn("this->a + 1", out)

    def test_a_member_chosen_by_a_condition_survives_a_plain_struct(self) -> None:
        """It is emitted as it was written, so the preprocessor still picks."""

        out = translate(
            "struct Box {\n int a;\n#ifdef WITH_EXTRA\n int b;\n#endif\n};\n"
            "int main(void){ Box b; b.a = 1; return b.a; }\n",
            "t.cpp",
        )
        self.assertIn("#ifdef WITH_EXTRA", out)
        self.assertIn("int b;", out)

    def test_a_base_chosen_by_a_condition_is_refused_by_name(self) -> None:
        """It used to leave the output without a word said."""

        said = self._refused(
            "struct A { int who() { return 1; } };\n"
            "struct B { int who() { return 2; } };\n"
            "struct D :\n#ifdef PICK_A\n A\n#else\n B\n#endif\n"
            "{ int mine() { return 10; } };\n"
            "int main(void){ D d; return d.who() + d.mine(); }\n"
        )
        self.assertIn("the head of struct D is split by", said)
        self.assertIn("#ifdef PICK_A", said)

    def test_a_template_head_is_not_read_as_a_split_one(self) -> None:
        """`template <class T>` matches the loose head pattern too.

        Read as a class head it is called `T`, and a conditional written
        anywhere after it would have been reported against that name.
        """

        out = translate(
            "#ifdef NOPE\n#define UNUSED 1\n#endif\n"
            "template <class T>\nstruct Box { T v; T get() { return v; } };\n"
            "int main(void){ Box<int> b; b.v = 4; return b.get(); }\n",
            "t.cpp",
        )
        self.assertIn("Box__int", out)

    def test_a_method_body_chosen_by_a_condition_is_left_alone(self) -> None:
        """A directive inside a body is not this stage's to answer."""

        out = translate(
            "struct T {\n int v() {\n#ifdef PICK_BIG\n return 100;\n"
            "#else\n return 1;\n#endif\n }\n};\n"
            "int main(void){ T t; return t.v(); }\n",
            "t.cpp",
        )
        self.assertIn("#ifdef PICK_BIG", out)
        self.assertIn("return 100", out)
        self.assertIn("return 1", out)

    def test_a_class_under_an_include_guard_is_still_one_class(self) -> None:
        """The commonest conditional of all, and nothing to refuse in it."""

        out = translate(
            "#ifndef K_HPP\n#define K_HPP\n"
            "class K { public: int n; K(){n=1;} int get(){return n;} };\n"
            "#endif\n"
            "int main(void){ K k; return k.get(); }\n",
            "t.cpp",
        )
        self.assertEqual(out.count("struct K {"), 1)


class ReadTheWayClangReads(unittest.TestCase):
    """What the text is before anything in this stage reads it.

    Every reader here blanks the literals first and takes a quote to open a
    literal that runs to the next quote. Two things in real files break that:
    prose inside an `#if 0` - `this doesn't compile` - whose apostrophe
    opened a character constant that ran on across the `#endif`, and a raw
    string, whose quotes are not its ends. Both are settled before the
    comments go: a dead arm is emptied and a raw string is cooked into the
    ordinary literal spelling the same bytes.
    """

    def test_prose_in_a_dead_arm_is_never_read_as_code(self) -> None:
        """One apostrophe, so nothing pairs with it.

        The arm was taken to run to the end of the file, and the C stage
        reported `this #if was never closed with #endif` on a program clang
        compiles without a word.
        """

        out = translate(
            "#if 0\nThis block doesn't compile.\n#endif\n"
            "struct S { int v() { return 5; } };\n"
            "int main(void){ S s; return s.v(); }\n",
            "t.cpp",
        )
        self.assertIn("return 5", out)
        self.assertNotIn("doesn", out)
        self.assertNotIn("#endif", out)

    def test_apostrophes_in_comments_and_literals_stay_where_they_are(self) -> None:
        out = translate(
            "#if 0\nIt isn't compiled.\n#endif\n"
            "// it's a comment\n/* and this one isn't\n   closed on its line */\n"
            "struct S { int v() { return '\\'' + 0; } };\n"
            "const char *s = \"it's \\\"quoted\\\"\";\n"
            "int main(void){ S s; return s.v(); }\n",
            "t.cpp",
        )
        self.assertIn("'\\''", out)
        self.assertIn("\"it's \\\"quoted\\\"\"", out)
        self.assertNotIn("compiled", out)

    def test_a_dead_arm_is_read_the_way_the_preprocessor_reads_one(self) -> None:
        """Directives and comments, and nothing else.

        A block comment hides an `#endif` inside it; a raw string does too;
        a quote nothing on its line closes is a stray character; and an
        `#include` in a dead arm names nothing this stage should paste.
        """

        out = translate(
            "#if 0 // switched off\n"
            "/* a comment holding\n#endif\n*/\n"
            'const char *s = R"(\n#endif\n)";\n'
            '"unterminated\n'
            "#include <no_such_header.h>\n"
            "struct T { int v() { return 1; } };\n"
            "#endif\n"
            "struct T { int v() { return 2; } };\n"
            "int main(void){ T t; return t.v(); }\n",
            "t.cpp",
        )
        self.assertIn("return 2", out)
        self.assertNotIn("return 1", out)
        self.assertNotIn("no_such_header", out)

    def test_the_arm_a_conditional_leaves_live_is_untouched(self) -> None:
        """Only what `_constant_arm` can read is emptied; a name is not."""

        out = translate(
            "#if 1\nint live = 1;\n#else\nint dead = 2;\n#endif\n"
            "#ifdef NAMED\nint named = 3;\n#endif\n"
            "int main(void){ return live; }\n",
            "t.cpp",
        )
        self.assertIn("int live = 1;", out)
        self.assertIn("int named = 3;", out)
        self.assertNotIn("int dead", out)

    def test_a_dead_arm_in_a_header_is_emptied_before_the_header_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "k.hpp").write_text(
                "#if 0\nThis header doesn't say much.\n#endif\n"
                "struct K { int v() { return 9; } };\n",
                encoding="utf-8",
            )
            entry = root / "main.cpp"
            entry.write_text(
                '#include "k.hpp"\nint main(void){ K k; return k.v(); }\n',
                encoding="utf-8",
            )
            out = translate(
                inline_local_includes(entry, (), set(), set()), str(entry)
            )
        self.assertIn("return 9", out)
        self.assertNotIn("doesn", out)

    def test_a_raw_string_is_one_literal(self) -> None:
        """`R"(a "b" c)"` reached the C stage as two strings and a name."""

        out = translate(
            'const char *s = R"(a "b" __LINE__ c\\n)";\n'
            "int main(void){ return s[0]; }\n",
            "t.cpp",
        )
        self.assertIn('"a \\"b\\" __LINE__ c\\\\n"', out)
        self.assertNotIn('R"', out)

    def test_a_delimiter_and_a_prefix_are_read(self) -> None:
        out = translate(
            'const char *a = R"xy(has )" inside)xy";\n'
            'const wchar_t *b = LR"(w"ide)";\n'
            'const char *c = u8R"(eight)";\n'
            "int main(void){ return 0; }\n",
            "t.cpp",
        )
        self.assertIn('"has )\\" inside"', out)
        self.assertIn('L"w\\"ide"', out)
        self.assertIn('u8"eight"', out)

    def test_a_name_ending_in_r_is_not_a_raw_string(self) -> None:
        """The prefix has to start a token: `FOOR"("` is a name and a string."""

        out = translate(
            '#define FOOR(x) x\n'
            'const char *s = FOOR"(" ")";\n'
            "int main(void){ return 0; }\n",
            "t.cpp",
        )
        self.assertIn('FOOR"(" ")"', out)

    def test_a_raw_string_keeps_the_line_count(self) -> None:
        """A `__LINE__` after a raw string that spans lines is still exact.

        The line breaks the string held come back after the literal, so
        nothing below moves; `__LINE__` is answered off the same text.
        """

        out = with_headers(
            'const char *two = R"(first\nsecond\nthird)"; int here = __LINE__;\n'
            "int main(void){ return here; }\n"
        )
        self.assertIn('"first\\nsecond\\nthird"', out)
        self.assertIn("int here = 3;", out)

    def test_a_raw_string_in_a_define_stays_one_directive(self) -> None:
        out = translate(
            '#define GREETING R"(say "hi"\nagain)" MORE\n'
            "int main(void){ return 0; }\n",
            "t.cpp",
        )
        self.assertIn('#define GREETING "say \\"hi\\"\\nagain"\\\n MORE', out)

    def test_an_endif_inside_a_live_raw_string_is_text(self) -> None:
        out = translate(
            "#if 1\n"
            'const char *s = R"(\n#endif\n)";\n'
            "#endif\n"
            "int main(void){ return s[0]; }\n",
            "t.cpp",
        )
        self.assertIn('"\\n#endif\\n"', out)


class SeveralFiles(unittest.TestCase):
    def test_a_class_from_a_shared_header_is_emitted_once(self) -> None:
        """Translated per file, the struct appeared once per includer.

        A struct defined twice is not C, and the error named a line in a
        header the user had written correctly.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            # The guard is `K_HPP` and not `K`: a guard sharing the class's
            # name defines the name away, and clang++ reads this header as an
            # anonymous class and no `K` at all. It passed here only because
            # this stage is in front of the preprocessor.
            (root / "k.hpp").write_text(
                "#ifndef K_HPP\n#define K_HPP\nclass K {\npublic:\n int n;\n"
                " K(){n=1;}\n int get(){return n;}\n};\n#endif\n",
                encoding="utf-8",
            )
            first = root / "a.cpp"
            first.write_text('#include "k.hpp"\nint helper(void){ K k; return k.get(); }\n', encoding="utf-8")
            second = root / "main.cpp"
            second.write_text('#include "k.hpp"\nint main(void){ K k; return k.get(); }\n', encoding="utf-8")
            out = translate_unity((second, first))
            self.assertEqual(out.count("struct K {"), 1)
            self.assertEqual(out.count("static void K__ctor"), 1)

    def test_one_file_spelled_two_ways_is_pasted_once(self) -> None:
        """`"Foo.h"` and `"foo.h"` are one file where case does not count.

        The pasted-once check compared the settled path, which says nothing
        about case, so both includes were read and the translator was handed
        two copies of every class in the header. That came out as `two
        definitions of foo_value() take the same arguments`, pointing at the
        header rather than at the second include - and an include guard did
        not save it, because this pass runs before the preprocessor and has
        no `#ifndef`.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "Foo.h").write_text(
                "#pragma once\nclass Foo { public: int n; Foo(){n=1;} };\n"
                "inline int foo_value(Foo f) { return f.n; }\n",
                encoding="utf-8",
            )
            if not (root / "foo.h").is_file():
                self.skipTest("this filesystem tells Foo.h and foo.h apart")
            source = root / "main.cpp"
            source.write_text(
                '#include "Foo.h"\n#include "foo.h"\n'
                "int main(void){ Foo f; return foo_value(f); }\n",
                encoding="utf-8",
            )
            pasted = inline_local_includes(source, [], set(), set())
            self.assertEqual(pasted.count("class Foo"), 1)
            # And the whole way through: two copies of a free function is
            # what the translator refused, and the message named the header.
            translate(pasted, str(source))

    def test_a_header_reached_through_a_symlink_is_pasted_once(self) -> None:
        """The other half of the same question: two names, one file.

        A settled path does follow a symlink, so this one worked already -
        it is here so that asking the filesystem for identity keeps answering
        it, whichever way the identity is asked for.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "real.hpp").write_text(
                "#pragma once\nclass R { public: int n; R(){n=2;} };\n"
                "inline int r_value(R r) { return r.n; }\n",
                encoding="utf-8",
            )
            try:
                (root / "alias.hpp").symlink_to("real.hpp")
            except (OSError, NotImplementedError):
                self.skipTest("this filesystem has no symlinks")
            source = root / "main.cpp"
            source.write_text(
                '#include "real.hpp"\n#include "./alias.hpp"\n'
                "int main(void){ R r; return r_value(r); }\n",
                encoding="utf-8",
            )
            pasted = inline_local_includes(source, [], set(), set())
            self.assertEqual(pasted.count("class R"), 1)
            translate(pasted, str(source))

    def test_the_same_header_quoted_and_angled_is_pasted_once(self) -> None:
        """Which brackets an include wears says where to look, not what.

        Found on the search path either way, it is the same file, and pasting
        it a second time would define the class twice.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "shared.hpp").write_text(
                "#pragma once\nclass S { public: int n; S(){n=3;} };\n"
                "inline int s_value(S s) { return s.n; }\n",
                encoding="utf-8",
            )
            source = root / "main.cpp"
            source.write_text(
                '#include "shared.hpp"\n#include <shared.hpp>\n'
                "int main(void){ S s; return s_value(s); }\n",
                encoding="utf-8",
            )
            pasted = inline_local_includes(source, (str(root),), set(), set())
            self.assertEqual(pasted.count("class S"), 1)
            translate(pasted, str(source))


class VendoredHeaders(unittest.TestCase):
    """A header the project supplies itself beats the one py2bin ships.

    py2bin carries its own text for a few dozen headers, and it used to reach
    for that text before it looked at the search path at all. A project that
    vendors its own `vector`, or points `--include` at an SDK holding a header
    of a name py2bin also has, was compiled against py2bin's copy instead -
    different macros, a different layout, and not a word said about it. A
    compiler searches the directories it was given first and falls back to its
    own, and so does this now.
    """

    def own(self, root: Path, named: str, text: str) -> None:
        (root / "own").mkdir(exist_ok=True)
        (root / "own" / named).write_text(text, encoding="utf-8")

    def test_the_projects_own_vector_wins_over_py2bins(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.own(root, "vector", "#pragma once\nclass Marker { public: int n; };\n")
            source = root / "main.cpp"
            source.write_text(
                "#include <vector>\nint main(void){ Marker m; m.n = 1; return m.n; }\n",
                encoding="utf-8",
            )
            pasted = inline_local_includes(
                source, (str(root / "own"),), set(), set()
            )
            self.assertIn("class Marker", pasted)
            self.assertNotIn("class vector", pasted)

    def test_the_quoted_spelling_reaches_it_too(self) -> None:
        """Which brackets it wears says where to look, not whose copy wins."""

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.own(root, "vector", "#pragma once\nclass Marker { public: int n; };\n")
            source = root / "main.cpp"
            source.write_text(
                '#include "vector"\nint main(void){ Marker m; m.n = 1; return m.n; }\n',
                encoding="utf-8",
            )
            pasted = inline_local_includes(
                source, (str(root / "own"),), set(), set()
            )
            self.assertIn("class Marker", pasted)
            self.assertNotIn("class vector", pasted)

    def test_a_c_header_under_its_cplusplus_name_too(self) -> None:
        """`<cstring>` is answered with py2bin's `<string.h>` when nobody
        else has one; a project that ships a `cstring` has one."""

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.own(root, "cstring", "#pragma once\n#define VENDORED_CSTRING 1\n")
            source = root / "main.cpp"
            source.write_text("#include <cstring>\nint main(void){ return 0; }\n", encoding="utf-8")
            pasted = inline_local_includes(
                source, (str(root / "own"),), set(), set()
            )
            self.assertIn("VENDORED_CSTRING", pasted)
            self.assertNotIn("#include <string.h>", pasted)

    def test_py2bins_own_headers_still_reach_each_other(self) -> None:
        """Overriding one of them must not take the rest apart.

        py2bin's <bitset> is written on top of py2bin's <string>. The include
        that reaches for it was written inside py2bin's own header, not by the
        program, so it keeps getting py2bin's - the way a real standard
        library protects itself by including reserved names nobody writes.
        Resolved against the search path instead, a project with a `string` of
        its own would have found <bitset> broken by it.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.own(root, "string", "#pragma once\nclass MyString { public: int n; };\n")
            source = root / "main.cpp"
            source.write_text(
                "#include <bitset>\n#include <string>\n"
                "int main(void){ MyString s; s.n = 1; std::bitset<8> b; return (int)b.count() + s.n; }\n",
                encoding="utf-8",
            )
            pasted = inline_local_includes(
                source, (str(root / "own"),), set(), set()
            )
            # Both are here: the project's own, because the program asked for
            # it, and py2bin's, because <bitset> asked for that one.
            self.assertIn("class MyString", pasted)
            self.assertIn("class string {", pasted)
            translate(pasted, str(source))

    def test_a_fetched_copy_does_not_shadow_what_py2bin_ships(self) -> None:
        """`--auto-fetch` downloads a header's neighbours along with it.

        A build that once fetched anything out of a Windows set leaves that
        set's copy of a header py2bin ships in the cache, and taking it would
        shadow py2bin's own with one that cannot compile here - for every
        build afterwards. A directory somebody named themselves is their own
        choice; that one is not.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            cache = root / ".py2bin-headers"
            cache.mkdir()
            (cache / "vector").write_text(
                "#pragma once\nclass Marker { public: int n; };\n", encoding="utf-8"
            )
            source = root / "main.cpp"
            source.write_text(
                "#include <vector>\nint main(void){ std::vector<int> v; v.push_back(1); return v[0]; }\n",
                encoding="utf-8",
            )
            pasted = inline_local_includes(source, (str(cache),), set(), set())
            self.assertIn("class vector", pasted)
            self.assertNotIn("class Marker", pasted)


class WhereItIsWritten(unittest.TestCase):
    """`__LINE__` and `__FILE__` against the file the user opened.

    The preprocessor runs after the paste and after the classes have been
    rewritten, so by then the line a token sits on is a line of the joined
    unit and the only file name left is the one the build started from.
    Both are answered while each file is still its own text.
    """

    def test_a_header_answers_its_own_line_and_its_own_name(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            header = root / "k.hpp"
            header.write_text(
                "#pragma once\n"
                "// a line\n"
                "inline int written_at(void){ return __LINE__; }\n"
                "inline const char *written_in(void){ return __FILE__; }\n",
                encoding="utf-8",
            )
            entry = root / "main.cpp"
            entry.write_text(
                '#include "k.hpp"\n'
                "int main(void){ return written_at() + __LINE__; }\n",
                encoding="utf-8",
            )
            out = inline_local_includes(entry, (), set(), set())
            self.assertIn("return 3; }", out)
            self.assertIn(f'return "{header}"; }}', out)
            self.assertIn("written_at() + 2;", out)

    def test_the_class_rewriting_does_not_move_it(self) -> None:
        """A method body is hoisted out of its class and lands elsewhere.

        Answered before that happens, so the number goes with the statement
        rather than staying behind at the line the statement left.
        """

        out = with_headers(
            "class K {\npublic:\n int asked(){ return __LINE__; }\n};\n"
            "int main(void){ K k; return k.asked(); }\n"
        )
        self.assertIn("return 3;", out)
        self.assertNotIn("__LINE__", out)

    def test_a_literal_that_spells_one_is_left_alone(self) -> None:
        out = with_headers('const char *s = "__LINE__ __FILE__";\n')
        self.assertIn('"__LINE__ __FILE__"', out)

    def test_a_macro_body_that_names_one_is_left_for_the_preprocessor(self) -> None:
        """Its value is the line of the *call*, which nothing here can know.

        Calls are expanded by the preprocessor, long after this text has been
        rewritten, so the line it reports is one in the translated unit and
        not the one the macro was called on. That is imprecise and it is left
        that way on purpose: the number goes in a log message, and refusing
        to build every program that owns a LOG macro is a worse answer than
        an approximate line in one. What is written in code, below, is exact.
        """

        with tempfile.TemporaryDirectory() as scratch:
            entry = Path(scratch) / "main.cpp"
            entry.write_text(
                "#include <cstdio>\n"
                "\n"
                '#define WHERE() printf("%d\\n", __LINE__)\n'
                "int main(void){ WHERE(); return 0; }\n",
                encoding="utf-8",
            )
            out = inline_local_includes(entry, (), set(), set())
            # Untouched in the directive, so the preprocessor still has one
            # to answer; the call site keeps naming the macro either way.
            self.assertIn("__LINE__", out)
            self.assertIn("WHERE()", out)


class Naming(unittest.TestCase):
    def test_the_suffixes_that_mean_cpp(self) -> None:
        self.assertTrue(is_cpp(Path("a.cpp")))
        self.assertTrue(is_cpp(Path("a.hpp")))
        self.assertFalse(is_cpp(Path("a.c")))
        self.assertFalse(is_cpp(Path("a.h")))


class ComVtableLayout(unittest.TestCase):
    """A COM interface's layout is its ABI, and nothing reports getting it wrong.

    A call through a vtable is a load and a branch: a method one slot away
    from where the object actually has it jumps into whatever is next, on an
    object somebody else built, in a process that was working a moment ago.
    """

    _INTERFACE = """#include <unknwn.h>
class IThing : public IUnknown {
public:
    virtual HRESULT DoIt(int n) = 0;
    virtual HRESULT Twice(int n) = 0;
};
class Thing : public IThing {
public:
    HRESULT QueryInterface(REFIID riid, void **o) { *o = (void *)this; return S_OK; }
    unsigned long AddRef() { return 1; }
    unsigned long Release() { return 0; }
    HRESULT DoIt(int n) { return (HRESULT)n; }
    HRESULT Twice(int n) { return (HRESULT)n; }
};
int main() { Thing t; return (int)t.DoIt(0); }
"""

    def _table(self, out: str, owner: str) -> "list[str]":
        found = re.search(
            rf"static void \*{owner}__vtable\[(\d+)\] = \{{([^}}]*)\}}", out
        )
        self.assertIsNotNone(found, f"no vtable emitted for {owner}")
        slots = [entry.strip() for entry in found.group(2).split(",")]
        self.assertEqual(len(slots), int(found.group(1)))
        return slots

    def test_iunknown_is_three_slots_and_not_four(self):
        """py2bin's own <unknwn.h> once gave IUnknown a virtual destructor,
        which is a fourth entry - and pushed every derived interface's methods
        one slot down from where COM puts them."""

        out = with_headers(self._INTERFACE)
        self.assertEqual(len(self._table(out, "IUnknown")), 3)

    def test_a_derived_interface_starts_at_slot_three(self):
        out = with_headers(self._INTERFACE)
        slots = self._table(out, "Thing")
        self.assertEqual(len(slots), 5)
        self.assertIn("QueryInterface", slots[0])
        self.assertIn("AddRef", slots[1])
        self.assertIn("Release", slots[2])
        self.assertIn("DoIt", slots[3])
        self.assertIn("Twice", slots[4])


class PartialSpecialisation(unittest.TestCase):
    """A class template written again for a shape of argument.

    Which copy a use gets is decided by which pattern is narrower, and
    getting that wrong is not a build failure - it is a different answer.
    """

    _SHAPES = """#include <stdio.h>
template <class T> struct Name { static const int id = 0; };
template <> struct Name<int> { static const int id = 1; };
template <class T> struct Name<T *> { static const int id = 2; };
template <class T> struct Name<T **> { static const int id = 3; };
int main() {
    return Name<double>::id + Name<int>::id
         + Name<double *>::id + Name<double **>::id;
}
"""

    def test_the_narrower_pattern_wins(self):
        """A copy is made for each use, and each use gets the narrowest
        pattern that fits it - the general one only where none does."""

        out = with_headers(self._SHAPES)
        self.assertIn("Name__double__id = 0", out)
        self.assertIn("Name__int__id = 1", out)
        self.assertIn("Name__double_p__id = 2", out)
        self.assertIn("Name__double_p_p__id = 3", out)

    def test_a_deeper_pattern_beats_a_shallower_one(self):
        """`T **` and `T *` both fit `int **`; C++ takes the first."""

        from py2bin.cpp_frontend import _how_narrow, _narrower_copy

        parameters = {"T"}
        self.assertGreater(
            _how_narrow(["T **"], parameters), _how_narrow(["T *"], parameters)
        )
        self.assertGreater(
            _how_narrow(["int"], parameters), _how_narrow(["T **"], parameters)
        )
        # `<T, T>` says the two arguments are the same, which `<T, U>` does not.
        self.assertGreater(
            _how_narrow(["T", "T"], parameters),
            _how_narrow(["T", "U"], {"T", "U"}),
        )

    def test_a_parameter_named_twice_has_to_match_twice(self):
        from py2bin.cpp_frontend import _narrower_copy

        entries = [([("T", True, False)], ["T", "T"], "{ int a; }", "struct")]
        self.assertIsNotNone(_narrower_copy(entries, ["int", "int"]))
        self.assertIsNone(_narrower_copy(entries, ["int", "char"]))

    def test_a_shape_that_does_not_fit_is_not_used(self):
        from py2bin.cpp_frontend import _narrower_copy

        entries = [([("T", True, False)], ["T *"], "{ int a; }", "struct")]
        self.assertIsNotNone(_narrower_copy(entries, ["int *"]))
        self.assertIsNone(_narrower_copy(entries, ["int"]))

    def test_two_classes_may_each_have_a_member_called_value(self):
        """Keyed by the member's name alone, the second took the first's -
        and a traits header is nothing but classes with a `value`."""

        out = with_headers(
            "struct A { static const int value = 1; };\n"
            "struct B { static const int value = 2; };\n"
            "int main() { return A::value + B::value; }\n"
        )
        self.assertIn("A__value", out)
        self.assertIn("B__value", out)
        self.assertNotIn("A::value", out)
        self.assertNotIn("B::value", out)

    def test_a_class_with_only_static_members_is_still_a_type(self):
        """C has no empty struct, and a traits class has no data at all."""

        out = with_headers(
            "struct A { static const int value = 1; };\n"
            "int main() { return A::value; }\n"
        )
        self.assertIn("__empty", out)


class PacksAndGuards(unittest.TestCase):
    """A parameter standing for however many, and a return type that decides
    whether the function is a candidate at all."""

    def test_a_pack_is_counted(self):
        out = with_headers(
            "template <class... Ts> struct arity "
            "{ static const int value = sizeof...(Ts); };\n"
            "int main() { return arity<int, char, double>::value; }\n"
        )
        self.assertIn("arity__int_char_double__value = 3", out)

    def test_a_pack_may_stand_for_nothing(self):
        out = with_headers(
            "template <class... Ts> struct arity "
            "{ static const int value = sizeof...(Ts); };\n"
            "int main() { return arity<>::value; }\n"
        )
        self.assertIn("= 0", out)

    def test_a_recursive_pack_stops_on_the_ordinary_function(self):
        """C++ prefers an ordinary function to a copy of a template, which is
        what ends the recursion. Renamed wholesale, each copy called itself
        with one argument fewer than it takes."""

        out = with_headers(
            "static int total(int a) { return a; }\n"
            "template <class... Rest> static int total(int a, Rest... rest) "
            "{ return a + total(rest...); }\n"
            "int main() { return total(1, 2, 3); }\n"
        )
        self.assertIn("total__int_int(", out)
        self.assertIn("total__int(", out)
        # The two-argument copy calls the one-argument copy, not itself.
        two = out[out.index("total__int_int("):]
        self.assertIn("total__int(", two[: two.index("}")])

    def test_a_guard_that_says_no_takes_the_function_out_of_the_running(self):
        out = with_headers(
            "template <bool B, class T> struct enable_if {};\n"
            "template <class T> struct enable_if<true, T> { typedef T type; };\n"
            "template <class T> struct is_pointer "
            "{ static const bool value = false; };\n"
            "template <class T> struct is_pointer<T *> "
            "{ static const bool value = true; };\n"
            "template <class T> typename enable_if<is_pointer<T>::value, int>::type"
            " kind(T v) { return 1; }\n"
            "template <class T> typename enable_if<!is_pointer<T>::value, int>::type"
            " kind(T v) { return 2; }\n"
            "int main() { int n = 5; return kind(&n) + kind(n); }\n"
        )
        # One copy per call, each from the pattern whose guard held.
        self.assertIn("kind__int_p", out)
        self.assertIn("kind__int", out)
        self.assertNotIn("enable_if", out.split("int main")[-1])

    def test_a_boolean_has_one_spelling(self):
        """`true` and `1` are the same answer, and a copy is named after it -
        two spellings made two copies of the same class."""

        from py2bin.cpp_frontend import _settled

        made = {"is_pointer__int": "struct is_pointer__int "
                                   "{ static const bool value = false; };"}
        self.assertEqual(_settled("is_pointer<int>::value", made), "0")
        self.assertEqual(_settled("!is_pointer<int>::value", made), "1")
        self.assertEqual(_settled("true", made), "1")
        self.assertEqual(_settled("!false", made), "1")
        self.assertIsNone(_settled("is_pointer<char>::value", made))


class ConditionalsThatMakeObjects(unittest.TestCase):
    """What `&&`, `||` and `?:` may leave unevaluated builds nothing then.

    An object a call answers, or a temporary written in place, is made ahead
    of its statement - which is ahead of the left of an `&&` too. So the
    right was evaluated whether or not it was reached: a string was built
    from `argv[5]` when there was no fifth argument, and a method was called
    through a null pointer. Each such conditional is now the `if` it means.
    """

    def test_the_right_of_an_and_is_built_only_when_reached(self) -> None:
        '`argc > 5 && std::string(argv[5]) == ...` crashed; `p && p->name()` called through null.'
        printed = _built_and_run(
            '// The right of `&&` and `||` is evaluated only when the left leaves it to decide - a string built from argv[5] or through a null pointer never is.\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <string>\n'
            'struct Item {\n'
            '    std::string label;\n'
            '    std::string name() const { printf("[name %s]", label.c_str()); return label; }\n'
            '};\n'
            'std::string tag(int i) { printf("[tag %d]", i); return i % 2 ? "odd" : "even"; }\n'
            'bool comment(const std::string &s) { return s.size() > 0 && s.substr(0, 1) == "#"; }\n'
            'bool blank(const std::string *s) { return s == nullptr || s->substr(0) == ""; }\n'
            'int main(int argc, char **argv) {\n'
            '    const char *none = nullptr;\n'
            '    bool help = argc > 5 && std::string(argv[5]) == "--help";\n'
            '    if (none != nullptr && std::string(none) == "x") printf("never\\n");\n'
            '    Item *p = nullptr;\n'
            '    bool named = p && p->name() == "x";\n'
            '    Item it{"x"};\n'
            '    p = &it;\n'
            '    bool again = p && p->name() == "x";\n'
            '    std::map<std::string, std::string> m;\n'
            '    m["k"] = "abc";\n'
            '    auto found = m.find("zz");\n'
            '    bool ab = found != m.end() && found->second.substr(0, 2) == "ab";\n'
            '    bool either = argc > 0 || tag(1) == "odd";\n'
            '    bool neither = argc < 0 || tag(2) == "even";\n'
            '    bool many = argc > 0 && tag(3) == "odd" && tag(4) == "odd" && tag(5) == "odd";\n'
            '    std::string hash = "#x", plain = "y", empty = "";\n'
            '    printf("\\n%d %d %d %d %d %d %d\\n", help, named, again, ab, either, neither, many);\n'
            '    printf("%d %d %d %d %d\\n", comment(hash), comment(plain), comment(empty), blank(nullptr), blank(&empty));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[name x][tag 2][tag 3][tag 4]\n0 0 1 0 1 1 0\n1 0 0 1 1\n')

    def test_an_arm_is_built_only_when_chosen(self) -> None:
        'Nested arms, an assignment, and a member of what parentheses hold.'
        printed = _built_and_run(
            '// Only the arm of `?:` that is chosen is evaluated, and what it builds is built then - in a declaration, an assignment, a nested arm and a member of what parentheses hold.\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'struct R {\n'
            '    int v;\n'
            '    R(int a) : v(a) { printf("[R%d]", a); }\n'
            '    bool ok() const { return v > 1; }\n'
            '};\n'
            'struct M { int v; M(int a) : v(a) {} };\n'
            'M operator+(const M &a, const M &b) { printf("[+]"); return M(a.v + b.v); }\n'
            'std::string name(int i) { printf("[name %d]", i); return "n" + std::to_string(i); }\n'
            'int main() {\n'
            '    bool a = false, b = true;\n'
            '    int z = a ? (b ? R(4).v : 2) : (b && R(5).ok() ? R(6).v : 7);\n'
            '    bool w = !(b && R(7).ok()) || (a ? R(8).ok() : R(9).ok());\n'
            '    int x = 1;\n'
            '    x += a ? R(10).v : 0;\n'
            '    M m1(1), m2(2);\n'
            '    int sum = a ? (m1 + m2).v : -1;\n'
            '    std::size_t length = (a ? name(1) : name(2)).size() + 1;\n'
            '    printf("\\n%d %d %d %d %d\\n", z, w, x, sum, (int)length);\n'
            '    std::string chosen = b ? name(3) : std::string("none");\n'
            '    printf("\\n%s\\n", chosen.c_str());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[R5][R6][R7][R9][name 2]\n6 1 1 -1 3\n[name 3]\nn3\n')

    def test_an_else_if_condition_waits_for_its_turn(self) -> None:
        "The rest of the chain becomes the `else`'s block, with its condition's objects at the top."
        printed = _built_and_run(
            '// An `else if` whose condition builds an object only when the branches before it were not taken.\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'std::string tag(int i) { printf("[tag %d]", i); return i % 2 ? "odd" : "even"; }\n'
            'int main() {\n'
            '    for (int i = 0; i < 4; i++) {\n'
            '        if (i == 0 && tag(i) == "even") printf("zero\\n");\n'
            '        else if (i == 1 && tag(i) == "odd") printf("one\\n");\n'
            '        else if (i > 5 || tag(i).size() == 4) printf("even-ish %d\\n", i);\n'
            '        else printf("other %d\\n", i);\n'
            '    }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[tag 0]zero\n[tag 1]one\n[tag 2]even-ish 2\n[tag 3]other 3\n')

    def test_a_conditional_statement_and_a_throw_arm(self) -> None:
        'A conditional whose value nothing reads is an `if`, and an arm that throws throws.'
        printed = _built_and_run(
            '// `c ? f(make(1)) : f(make(2));` as a statement, and a throw as the arm of a conditional: one arm runs.\n'
            '#include <cstdio>\n'
            '#include <stdexcept>\n'
            '#include <string>\n'
            'void say(const std::string &s) { printf("%s\\n", s.c_str()); }\n'
            'std::string make(int i) { printf("[make %d]", i); return "m" + std::to_string(i); }\n'
            'int checked(int x) { return x >= 0 ? x : throw std::invalid_argument("negative " + std::to_string(x)); }\n'
            'int main() {\n'
            '    for (int i = 0; i < 2; i++) { i ? say(make(1)) : say(make(2)); }\n'
            '    bool go = true;\n'
            '    go && (say(make(3)), true);\n'
            '    try {\n'
            '        printf("%d\\n", checked(4));\n'
            '        printf("%d\\n", checked(-2));\n'
            '    } catch (const std::invalid_argument &e) {\n'
            '        printf("caught %s\\n", e.what());\n'
            '    }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[make 2]m2\n[make 1]m1\n[make 3]m3\n4\ncaught negative -2\n')

    def test_the_condition_is_written_as_an_if(self) -> None:
        out = translate(with_headers(
            "#include <string>\n"
            "int main(int argc, char **argv) { bool v = argc > 1 && std::string(argv[1]) == \"-v\"; return v ? 0 : 1; }\n"
        ))
        self.assertIn("__py2bin_both_", out)
        self.assertRegex(out, r"if \(argc > 1\)")

class StreamChainsAndSections(unittest.TestCase):
    """What C++17 sequences, and where a label leaves an object."""

    def test_a_chain_writes_its_left_before_its_right_is_made(self) -> None:
        '`os << a << f()`: everything to the left is written before f() runs.'
        printed = _built_and_run(
            "// C++17 writes `os << a << f()` left to right: what is to the left is written before f() runs, through cout, a string stream and an inserter of the program's own.\n"
            '#include <iostream>\n'
            '#include <sstream>\n'
            '#include <string>\n'
            'struct V {\n'
            '    int v;\n'
            '    V(int a) : v(a) {}\n'
            '};\n'
            'std::ostream &operator<<(std::ostream &os, const V &p) { return os << "V" << p.v; }\n'
            'int f() { std::cout << "[f]"; return 7; }\n'
            'std::string label(int i) { std::cout << "[label " << i << "]"; return "L" + std::to_string(i); }\n'
            'struct Item {\n'
            '    int id;\n'
            '    std::string name() const { std::cout << "[name]"; return "item" + std::to_string(id); }\n'
            '};\n'
            'std::ostream &operator<<(std::ostream &os, const Item &it) { return os << "(" << it.name() << ")"; }\n'
            'int main() {\n'
            '    std::cout << "a" << V(f()) << "\\n";\n'
            '    std::cout << "b" << label(1) << "c" << label(2) << "\\n";\n'
            '    std::ostringstream ss;\n'
            '    ss << "s" << label(3) << "t" << label(4);\n'
            '    std::cout << "\\n" << ss.str() << "\\n";\n'
            '    Item it{7};\n'
            '    std::cout << "x" << it << "y" << label(5) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a[f]V7\nb[label 1]L1c[label 2]L2\n[label 3][label 4]\nsL3tL4\nx([name]item7)y[label 5]L5\n')

    def test_a_case_section_makes_its_objects_after_its_label(self) -> None:
        'Made in front of the label, the object was jumped past and taken apart unbuilt.'
        printed = _built_and_run(
            '// An object made for a statement after a `case` label is made after the label - falling through, in a nested switch, in a section already braced and in the last one, which declares.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'std::string name(int k) { return "n" + std::to_string(k); }\n'
            'std::string word(int i) { return i == 1 ? std::string("one") : std::string("other"); }\n'
            'int main() {\n'
            '    for (int k = 0; k < 3; k++) {\n'
            '        switch (k) {\n'
            '        case 1: std::cout << word(k) << "\\n"; break;\n'
            '        default: std::cout << "-" << word(k).size() << "\\n"; break;\n'
            '        }\n'
            '    }\n'
            '    for (int k = 0; k < 5; k++) {\n'
            '        switch (k) {\n'
            '        case 0:\n'
            '            std::cout << "zero " << name(k);\n'
            '        case 1:\n'
            '            std::cout << " fell " << name(k + 10) << "\\n";\n'
            '            break;\n'
            '        case 2: {\n'
            '            std::string s = name(k);\n'
            '            std::cout << s << "\\n";\n'
            '        } break;\n'
            '        case 3:\n'
            '            switch (k * 2) {\n'
            '            case 6: std::cout << "inner " << name(6) << "\\n"; break;\n'
            '            default: break;\n'
            '            }\n'
            '            break;\n'
            '        default:\n'
            '            std::string last = name(k) + "!";\n'
            '            std::cout << last << "\\n";\n'
            '            break;\n'
            '        }\n'
            '    }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '-5\none\n-5\nzero n0 fell n10\n fell n11\nn2\ninner n6\nn4!\n')

    def test_a_goto_label_makes_its_objects_each_time(self) -> None:
        'Jumped back to, the statement after a label makes its object again.'
        printed = _built_and_run(
            '// A statement a `goto` jumps back to makes its object each time it runs, not once in front of the label.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'std::string word(int k) { return k == 1 ? std::string("one") : std::string("more"); }\n'
            'int main() {\n'
            '    int k = 0;\n'
            'again:\n'
            '    std::cout << word(k) << "\\n";\n'
            '    k++;\n'
            '    if (k < 3) goto again;\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'more\none\nmore\n')

    def test_a_brace_temporary_is_an_operand(self) -> None:
        '`os << P{5, 6}` is a P built from the list, not a block.'
        printed = _built_and_run(
            '// `P{5, 6}` written as an operand - of `<<`, `+` and `==` - is an object built from the list, not a block.\n'
            '#include <iostream>\n'
            'struct P { int x, y; };\n'
            'std::ostream &operator<<(std::ostream &os, const P &p) { return os << "(" << p.x << "," << p.y << ")"; }\n'
            'P operator+(const P &a, const P &b) { return P{a.x + b.x, a.y + b.y}; }\n'
            'bool operator==(const P &a, const P &b) { return a.x == b.x && a.y == b.y; }\n'
            'int f() { std::cout << "[f]"; return 7; }\n'
            'int main() {\n'
            '    P p{3, 4};\n'
            '    std::cout << p << " and " << P{5, 6} << std::endl;\n'
            '    std::cout << "a" << P{f(), 6} << std::endl;\n'
            '    P t = P{1, 1} + P{2, 2};\n'
            '    bool same = P{3, 3} == t;\n'
            '    std::cout << t << " " << same << std::endl;\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '(3,4) and (5,6)\na[f](7,6)\n(3,3) 1\n')

    def test_a_vector_of_a_two_word_type(self) -> None:
        '`items[i].~T()` with `T = long long` has no destructor to run.'
        printed = _built_and_run(
            '// A vector of `long long` copied and assigned: the element type is two words, and has no destructor to run.\n'
            '#include <cstdio>\n'
            '#include <vector>\n'
            'long long fib(int n, std::vector<long long> &memo) {\n'
            '    if (n < 2) return n;\n'
            '    if (memo[n] != -1) return memo[n];\n'
            '    memo[n] = fib(n - 1, memo) + fib(n - 2, memo);\n'
            '    return memo[n];\n'
            '}\n'
            'int main() {\n'
            '    std::vector<long long> memo(91, -1);\n'
            '    long long big = fib(90, memo);\n'
            '    std::vector<long long> copy = memo;\n'
            '    std::vector<unsigned long long> other(3, 7);\n'
            '    copy = memo;\n'
            '    printf("%lld %lld %llu\\n", big, copy[89], other[2]);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '2880067194370816120 1779979416004714189 7\n')

    def test_a_switch_section_is_a_block(self) -> None:
        out = translate(with_headers(
            "#include <string>\n"
            "std::string w(int k) { return k ? std::string(\"a\") : std::string(\"b\"); }\n"
            "int main() { int n = 0; switch (n) { case 0: n = (int)w(n).size(); break; default: n = 2; } return n; }\n"
        ))
        self.assertRegex(out, r"case 0:\s*\{")

class StreamFormatting(unittest.TestCase):
    """Every stream formats every scalar the way libc++ does.

    `cout` took no `bool`, no `float`, no `short` and no `long long`, and no
    stream knew `fixed`, `hex`, `left` or `boolalpha`; a string stream did
    not know `setw`. One formatting core, and one block of `<<` forms over
    each stream's own way of writing, is what every stream has now.
    """

    def test_every_scalar_type(self) -> None:
        'bool under boolalpha and not, short, the unsigned and the long long types, float, and the three chars.'
        printed = _built_and_run(
            '// Every scalar type C++ gives the stream a form for: bool (and boolalpha), short, unsigned short, long long, unsigned long long, float, signed and unsigned char.\n'
            '#include <iostream>\n'
            'int main() {\n'
            '    bool b = true, c = false;\n'
            '    short s = -3; unsigned short us = 65535;\n'
            '    long long ll = -1234567890123LL; unsigned long long ull = 18446744073709551615ULL;\n'
            '    float f = 1.5f; double d = 2.25;\n'
            "    signed char sc = 'A'; unsigned char uc = 'B'; char ch = 'C';\n"
            '    std::cout << b << c << " " << s << " " << us << " " << ll << " " << ull << "\\n";\n'
            '    std::cout << f << " " << d << " " << sc << uc << ch << " " << 1e100 << " " << -0.0 << " " << 0.1f << "\\n";\n'
            '    std::cout << std::boolalpha << b << " " << c << " " << (3 > 2) << std::noboolalpha << " " << b << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '10 -3 65535 -1234567890123 18446744073709551615\n1.5 2.25 ABC 1e+100 -0 0.1\ntrue false true 1\n')

    def test_fixed_scientific_and_precision(self) -> None:
        'The float field and the precision, set by manipulator and by member.'
        printed = _built_and_run(
            '// fixed, scientific, uppercase and defaultfloat at a precision set by setprecision and by precision(), and showpos on doubles.\n'
            '#include <iostream>\n'
            '#include <iomanip>\n'
            'int main() {\n'
            '    double v = 3.14159265358979, big = 12345678.9, tiny = 0.000012345;\n'
            '    std::cout << v << " " << big << " " << tiny << "\\n";\n'
            '    std::cout << std::fixed << std::setprecision(2) << v << " " << big << " " << tiny << "\\n";\n'
            '    std::cout << std::scientific << v << " " << big << " " << tiny << "\\n";\n'
            '    std::cout << std::uppercase << v << std::nouppercase << " " << std::defaultfloat << std::setprecision(10) << v << "\\n";\n'
            '    std::cout << std::setprecision(0) << v << " " << std::fixed << v << " " << std::setprecision(6) << std::defaultfloat << 100.0 << "\\n";\n'
            '    std::cout << std::showpos << 1.5 << " " << -1.5 << " " << 0.0 << std::noshowpos << "\\n";\n'
            '    std::cout.precision(4);\n'
            '    std::cout << v << " " << std::cout.precision() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3.14159 1.23457e+07 1.2345e-05\n3.14 12345678.90 0.00\n3.14e+00 1.23e+07 1.23e-05\n3.14E+00 3.141592654\n3 3 100\n+1.5 -1.5 +0\n3.142 4\n')

    def test_bases_with_their_prefix_and_sign(self) -> None:
        'hex and oct of a signed value are its bits; showbase gives zero no prefix.'
        printed = _built_and_run(
            "// hex, oct and dec - signed values as their type's bits - with showbase, uppercase and showpos as libc++ applies them.\n"
            '#include <iostream>\n'
            '#include <iomanip>\n'
            'int main() {\n'
            '    int n = 255, m = -1; long l = -2; unsigned u = 4000000000u;\n'
            '    std::cout << std::hex << n << " " << m << " " << l << " " << u << std::dec << " " << n << "\\n";\n'
            '    std::cout << std::oct << n << " " << 0 << std::dec << "\\n";\n'
            '    std::cout << std::showbase << std::hex << n << " " << 0 << " " << std::oct << n << " " << 0 << std::dec << " " << n << std::noshowbase << "\\n";\n'
            '    std::cout << std::uppercase << std::showbase << std::hex << 48879 << std::nouppercase << std::noshowbase << std::dec << "\\n";\n'
            '    std::cout << std::showpos << 5 << " " << -5 << " " << 0 << " " << 5u << std::noshowpos << "\\n";\n'
            '    short sh = -1;\n'
            '    std::cout << std::hex << sh << " " << (long long)-1 << std::dec << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'ff ffffffff fffffffffffffffe ee6b2800 255\n377 0\n0xff 0 0377 0 255\n0XBEEF\n+5 -5 +0 5\nffff ffffffffffffffff\n')

    def test_widths_fills_and_alignment(self) -> None:
        'left, right and internal; a boolalpha bool is unpadded and leaves the width.'
        printed = _built_and_run(
            '// setw, setfill, left, right and internal, width() and fill(), and a boolalpha bool that leaves the width for the next value.\n'
            '#include <iostream>\n'
            '#include <iomanip>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::string name = "ab";\n'
            '    std::cout << "[" << std::setw(6) << 42 << "][" << std::left << std::setw(6) << 42 << "][" << std::right << std::setw(6) << name << "]\\n";\n'
            '    std::cout << "[" << std::setfill(\'*\') << std::setw(8) << -3.5 << "][" << std::internal << std::setw(8) << -42 << "][" << std::setw(8) << std::showbase << std::hex << 255 << std::dec << std::noshowbase << "]\\n";\n'
            '    std::cout << std::setfill(\' \') << std::left << "[" << std::setw(5) << \'x\' << "][" << std::setw(4) << true << "][" << std::setw(7) << std::boolalpha << false << "]\\n";\n'
            '    std::cout << std::right;\n'
            '    std::cout.width(5); std::cout.fill(\'0\'); std::cout << 7 << "|" << 8 << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[    42][42    ][    ab]\n[****-3.5][-*****42][0x****ff]\n[x    ][1   ][false]\n     00007|8\n')

    def test_cerr_is_standard_error(self) -> None:
        'Only what cout wrote is on standard output.'
        printed = _built_and_run(
            '// cerr and clog write to standard error, so standard output holds only what cout wrote.\n'
            '#include <iostream>\n'
            'int main() {\n'
            '    std::cout << "out1\\n";\n'
            '    std::cerr << "err1\\n";\n'
            '    std::clog << "log1\\n";\n'
            '    std::cout << "out2" << std::endl;\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'out1\nout2\n')

    def test_a_string_stream_formats_like_cout(self) -> None:
        'setw, fixed, hex and boolalpha in a string stream.'
        printed = _built_and_run(
            '// A string stream formats as cout does: fixed, setw, hex, boolalpha, setfill and a float.\n'
            '#include <iostream>\n'
            '#include <iomanip>\n'
            '#include <sstream>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::ostringstream os;\n'
            '    os << std::fixed << std::setprecision(3) << 3.14159 << "|" << std::setw(5) << 42 << "|" << std::hex << 255 << "|" << true << "|" << 1.5f;\n'
            '    std::cout << os.str() << "\\n";\n'
            '    std::stringstream ss;\n'
            '    ss << std::boolalpha << false << " " << std::setfill(\'0\') << std::setw(4) << 7 << " " << (short)-2 << " " << 2.5;\n'
            '    std::cout << ss.str() << "\\n";\n'
            '    std::string line = ss.str();\n'
            '    std::istringstream in("12 34");\n'
            '    int a = 0, b = 0;\n'
            '    in >> a >> b;\n'
            '    std::cout << a + b << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3.142|   42|ff|1|1.500\nfalse 0007 -2 2.5\n46\n')

    def test_flags_set_and_restored(self) -> None:
        'setf with a mask, unsetf, and flags() saved and given back.'
        printed = _built_and_run(
            '// setf with a field mask, unsetf, and flags() saved and restored through ios_base::fmtflags.\n'
            '#include <iostream>\n'
            'int main() {\n'
            '    std::cout.setf(std::ios::fixed, std::ios::floatfield);\n'
            '    std::cout.precision(3);\n'
            '    std::cout << 2.0 << "\\n";\n'
            '    std::cout.unsetf(std::ios::floatfield);\n'
            '    std::cout << 2.0 << "\\n";\n'
            '    std::ios_base::fmtflags saved = std::cout.flags();\n'
            '    std::cout.setf(std::ios::hex, std::ios::basefield);\n'
            '    std::cout << 255 << "\\n";\n'
            '    std::cout.flags(saved);\n'
            '    std::cout << 255 << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '2.000\n2\nff\n255\n')

    def test_enums_and_fixed_width_types(self) -> None:
        'An enumerator is an int to the stream; uint8_t is a char; sizeof is a size.'
        printed = _built_and_run(
            '// An enum and its enumerators print as ints, uint8_t as a character, and sizeof as a size_t.\n'
            '#include <iostream>\n'
            '#include <cstdint>\n'
            '#include <cstddef>\n'
            'enum Color { Red, Green = 5, Blue };\n'
            'enum class Mode : int { A = 1, B = 2 };\n'
            'int main() {\n'
            '    Color c = Blue;\n'
            '    std::size_t n = 7;\n'
            '    std::uint8_t byte = 65;\n'
            '    std::int64_t big = -5;\n'
            '    std::uint16_t half = 300;\n'
            '    std::cout << c << " " << Green << " " << n << " " << byte << " " << big << " " << half << " " << static_cast<int>(Mode::B) << "\\n";\n'
            '    std::cout << sizeof(int) << " " << \'a\' + 1 << " " << (char)(\'a\' + 1) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6 5 7 A -5 300 2\n4 98 b\n')

    def test_a_fundamental_type_has_one_spelling(self) -> None:
        from py2bin.cpp_frontend import _type_code

        self.assertEqual(_type_code("unsigned"), _type_code("unsigned int"))
        self.assertEqual(_type_code("long int"), _type_code("long"))
        self.assertEqual(_type_code("const unsigned short int *"), _type_code("unsigned short *"))

    def test_a_comparison_is_a_truth_value(self) -> None:
        from py2bin.cpp_frontend import _a_truth_value

        self.assertTrue(_a_truth_value("a < b"))
        self.assertTrue(_a_truth_value("x == y && z"))
        self.assertTrue(_a_truth_value("!done"))
        self.assertFalse(_a_truth_value("std::vector<int>()"))
        self.assertFalse(_a_truth_value("a << b"))
        self.assertFalse(_a_truth_value("p->q"))


class ReadingStandardInput(unittest.TestCase):
    """`std::cin`, which py2bin did not have at all.

    A formatted read skips the spaces in front, fails where nothing of its
    type is there - leaving zero, as C++11 says - and the end of the input is
    the end-of-file state. One buffer under every read, filled from standard
    input a block at a time.
    """

    def test_numbers_words_and_a_char(self) -> None:
        'One chain of reads, and a read past the end that fails.'
        printed = _built_and_run(
            '// cin reads an int, a word, a double, a long long, an unsigned and a char in one chain, and the next read at the end fails and leaves its value.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'int main() {\n'
            '    int n; std::string name; double d; long long big; unsigned u; char c;\n'
            '    std::cin >> n >> name >> d >> big >> u >> c;\n'
            '    std::cout << n * 2 << " " << name << " " << d << " " << big << " " << u << " " << c << "\\n";\n'
            '    int more = 7;\n'
            '    std::cin >> more;\n'
            '    std::cout << more << " " << std::cin.fail() << " " << std::cin.eof() << "\\n";\n'
            '    return 0;\n'
            '}\n',
            given='21 bob 2.5\n-9000000000 4000000000 Z\n',
        )
        if printed is not None:
            self.assertEqual(printed, '42 bob 2.5 -9000000000 4000000000 Z\n7 1 1\n')

    def test_until_the_input_ends(self) -> None:
        '`while (cin >> x)` stops at the end of the input.'
        printed = _built_and_run(
            '// while (cin >> x) reads until the input ends, across lines and spaces, and leaves eof set.\n'
            '#include <iostream>\n'
            'int main() {\n'
            '    long total = 0; int x; int count = 0;\n'
            '    while (std::cin >> x) { total += x; count++; }\n'
            '    std::cout << count << " " << total << " " << std::cin.eof() << "\\n";\n'
            '    return 0;\n'
            '}\n',
            given='1 2 3\n4\n\n 5  \n',
        )
        if printed is not None:
            self.assertEqual(printed, '5 15 1\n')

    def test_lines_after_a_number(self) -> None:
        '`ignore` to the end of a line, then `getline` to the end of the input.'
        printed = _built_and_run(
            '// A number, ignore() to the end of its line, then getline() to the end - an empty line and a last line with no newline included.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <limits>\n'
            'int main() {\n'
            '    int n; std::cin >> n;\n'
            "    std::cin.ignore(std::numeric_limits<std::streamsize>::max(), '\\n');\n"
            '    std::string line; int lines = 0;\n'
            '    while (std::getline(std::cin, line)) { lines++; std::cout << "[" << line << "]"; }\n'
            '    std::cout << "\\n" << n << " " << lines << "\\n";\n'
            '    return 0;\n'
            '}\n',
            given='3 trailing words\nfirst line\n\nthird has  spaces\nlast-without-newline',
        )
        if printed is not None:
            self.assertEqual(printed, '[first line][][third has  spaces][last-without-newline]\n3 4\n')

    def test_a_read_that_fails(self) -> None:
        'A word where a number goes, `clear()`, and a number past `int`.'
        printed = _built_and_run(
            '// A word where a number goes fails and leaves zero; clear() lets the word be read; a number past int fails and leaves the largest int.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'int main() {\n'
            '    int a = 5, b = 6;\n'
            '    std::cin >> a;\n'
            '    std::cout << a << " " << std::cin.fail() << "\\n";\n'
            '    std::cin.clear();\n'
            '    std::string word; std::cin >> word;\n'
            '    std::cin >> b;\n'
            '    std::cout << word << " " << b << " " << std::cin.good() << "\\n";\n'
            '    int big = 1;\n'
            '    std::cin >> big;\n'
            '    std::cout << big << " " << std::cin.fail() << "\\n";\n'
            '    return 0;\n'
            '}\n',
            given='abc 42 99999999999\n',
        )
        if printed is not None:
            self.assertEqual(printed, '0 1\nabc 42 1\n2147483647 1\n')

    def test_the_fast_input_idiom(self) -> None:
        '`sync_with_stdio(false)` and `tie(nullptr)`, and reads through references.'
        printed = _built_and_run(
            '// sync_with_stdio(false) and cin.tie(nullptr), then a count and that many numbers read through a reference loop and printed sorted.\n'
            '#include <iostream>\n'
            '#include <vector>\n'
            '#include <algorithm>\n'
            'int main() {\n'
            '    std::ios::sync_with_stdio(false);\n'
            '    std::cin.tie(nullptr);\n'
            '    int n; std::cin >> n;\n'
            '    std::vector<int> v(n);\n'
            '    for (int &x : v) std::cin >> x;\n'
            '    std::sort(v.begin(), v.end());\n'
            "    for (int x : v) std::cout << x << ' ';\n"
            "    std::cout << '\\n';\n"
            '    return 0;\n'
            '}\n',
            given='6\n5 -2 9 0 3 3\n',
        )
        if printed is not None:
            self.assertEqual(printed, '-2 0 3 3 5 9 \n')

    def test_every_character(self) -> None:
        '`while (cin.get(c))` asks the stream, not the pointer standing in for it.'
        printed = _built_and_run(
            '// while (cin.get(c)) takes every character, spaces and newlines included.\n'
            '#include <iostream>\n'
            'int main() {\n'
            '    char c; int spaces = 0, letters = 0;\n'
            "    while (std::cin.get(c)) { if (c == ' ') spaces++; else if (c != '\\n') letters++; }\n"
            '    std::cout << spaces << " " << letters << "\\n";\n'
            '    return 0;\n'
            '}\n',
            given='a b  cd\nef g\n',
        )
        if printed is not None:
            self.assertEqual(printed, '4 7\n')

    def test_nothing_to_read(self) -> None:
        'Reads at the end of empty input leave their values.'
        printed = _built_and_run(
            '// With nothing to read, a read fails and leaves its values, and getline leaves its string.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'int main() {\n'
            '    int x = 3; std::string s = "keep";\n'
            '    std::cin >> x >> s;\n'
            '    std::cout << x << " " << s << " " << std::cin.eof() << std::cin.fail() << "\\n";\n'
            '    std::string line = "z";\n'
            '    std::cout << (std::getline(std::cin, line) ? 1 : 0) << " " << line << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 keep 11\n0 z\n')

    def test_hex_ws_and_noskipws(self) -> None:
        'The manipulators a read takes.'
        printed = _built_and_run(
            "// cin >> hex reads a hex number, ws skips to a line's text for getline, and noskipws reads the spaces as characters.\n"
            '#include <iostream>\n'
            '#include <string>\n'
            'int main() {\n'
            '    int h; std::cin >> std::hex >> h >> std::dec;\n'
            '    int d; std::cin >> d;\n'
            '    std::string rest;\n'
            '    std::getline(std::cin >> std::ws, rest);\n'
            '    char a, b;\n'
            '    std::cin >> std::noskipws >> a >> b;\n'
            '    std::cout << h << " " << d << " [" << rest << "] [" << a << b << "]\\n";\n'
            '    return 0;\n'
            '}\n',
            given='ff 12\n   the rest\n x\n',
        )
        if printed is not None:
            self.assertEqual(printed, '255 12 [the rest] [ x]\n')

    def test_members_and_elements(self) -> None:
        'Read into the member and the element themselves, not into copies.'
        printed = _built_and_run(
            '// cin >> p.x >> v[0] reads into the member and the element, not copies of them.\n'
            '#include <iostream>\n'
            '#include <vector>\n'
            'struct P { int x, y; };\n'
            'int main() { P p; std::vector<int> v(2); std::cin >> p.x >> p.y >> v[0] >> v[1]; std::cout << p.x + p.y + v[0] + v[1] << "\\n"; return 0; }\n',
            given='1 2 3 4\n',
        )
        if printed is not None:
            self.assertEqual(printed, '10\n')

    def test_a_precision_and_typedefs_of_fundamental_types(self) -> None:
        from py2bin.cpp_frontend import _canonical_builtin

        self.assertEqual(_canonical_builtin("size_t"), "unsigned long")
        self.assertEqual(_canonical_builtin("int64_t"), "long long")
        self.assertEqual(_canonical_builtin("unsigned"), "unsigned int")

    def test_numeric_limits_of_a_typedef(self) -> None:
        '`numeric_limits<size_t>::max()` answered zero: the general copy, for a type it took as its own.'
        printed = _built_and_run(
            '// numeric_limits of size_t, int64_t, uint8_t and int32_t is the copy for the type each names.\n'
            '#include <iostream>\n'
            '#include <limits>\n'
            '#include <cstdint>\n'
            '#include <cstddef>\n'
            'int main() {\n'
            '    std::cout << std::numeric_limits<std::size_t>::max() << " " << std::numeric_limits<std::int64_t>::min() << " "\n'
            '              << (int)std::numeric_limits<std::uint8_t>::max() << " " << std::numeric_limits<std::int32_t>::max() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '18446744073709551615 -9223372036854775808 255 2147483647\n')

    def test_a_sum_of_elements(self) -> None:
        'Two numbers added are the type C++ converts them to.'
        printed = _built_and_run(
            '// cout << v[0] + v[1] + v[2] prints an int: two numbers added are the type C++ converts them to.\n'
            '#include <iostream>\n'
            '#include <vector>\n'
            'int main() { std::vector<int> v(3, 2); std::cout << v[0] + v[1] + v[2] << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6\n')

    def test_a_reference_parameter(self) -> None:
        '`(*x)` is the object a reference names.'
        printed = _built_and_run(
            '// A reference parameter read from a string stream and written to cout.\n'
            '#include <iostream>\n'
            '#include <sstream>\n'
            'void show(int &x) { std::cout << x << "\\n"; }\n'
            'void read(int &x) { std::istringstream in("7"); in >> x; }\n'
            'int main() { int a = 0; read(a); show(a); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '7\n')


if __name__ == "__main__":
    unittest.main()


class Subobjects(unittest.TestCase):
    """A class holding another, and what C does not do for you.

    C++ builds the base and every class-typed member before the constructor
    body runs. C does nothing at all, so the held object read whatever was on
    the stack - `car.total()` answered 125732 where it should have answered
    104. A wrong answer, not a failure, which is the worst kind to ship.
    """

    _COMPOSED = """class Engine {
public:
    int power;
    Engine() { power = 100; }
    int rate() { return power; }
};
class Car {
public:
    Engine motor;
    int wheels;
    Car() { wheels = 4; }
    int total() { return motor.rate() + wheels; }
};
int main(void) { Car c; return c.total(); }
"""

    def test_a_held_object_is_constructed_first(self) -> None:
        out = translate(self._COMPOSED, "c.cpp")
        constructor = out[out.index("Car__ctor"):]
        self.assertIn("Engine__ctor(&this->motor);", constructor)
        self.assertLess(
            constructor.index("Engine__ctor"), constructor.index("wheels = 4")
        )

    def test_a_held_object_is_a_receiver(self) -> None:
        # `motor.rate()` is a call on a member, which qualifying alone left as
        # `this->motor.rate()` - a struct with no such field.
        self.assertIn("Engine__rate(&this->motor)", translate(self._COMPOSED, "c.cpp"))

    def test_the_class_it_holds_is_defined_first(self) -> None:
        # C needs the complete type to lay the field out, and source order is
        # not that order.
        out = translate(self._COMPOSED, "c.cpp")
        self.assertLess(out.index("struct Engine {"), out.index("struct Car {"))

    def test_a_base_needing_arguments_is_refused(self) -> None:
        source = """class Base { public: int v; Base(int a) { v = a; } };
class Derived : public Base { public: Derived() { } };
int main(void) { Derived d; return 0; }
"""
        with self.assertRaisesRegex(CppTranslationError, "initialiser list"):
            translate(source, "d.cpp")


class Arrays(unittest.TestCase):
    _BANK = """class Cell {
public:
    int n;
    Cell() { n = 5; }
    int get() { return n; }
};
int main(void) { Cell bank[3]; return bank[0].get(); }
"""

    def test_every_element_is_default_constructed(self) -> None:
        out = translate(self._BANK, "b.cpp")
        self.assertIn("Cell__ctor(&bank[", out)
        self.assertIn("for (", out)

    def test_an_element_is_a_receiver(self) -> None:
        self.assertIn("Cell__get(&bank[0])", translate(self._BANK, "b.cpp"))


class DeepInheritance(unittest.TestCase):
    _CHAIN = """class A { public: int v; A() { v = 1; } };
class B : public A { public: B() { v = 2; } };
class C : public B { public: C() { v = 3; } int deep() { return v; } };
int main(void) { C c; return c.deep(); }
"""

    def test_a_name_two_levels_up_walks_both(self) -> None:
        # One hop named a member the middle class does not have.
        self.assertIn("this->__base.__base.v", translate(self._CHAIN, "c.cpp"))


class Scopes(unittest.TestCase):
    """A function is a scope, and the file is not one.

    Rewritten as a single body, a variable declared in one function was in
    scope for every later one - and its destructor was placed at the end of
    the *last* function in the file. The compiler then named an undeclared
    variable, pointing into somebody else's function.
    """

    _TWO = """class T { public: int id; T() { id = 7; } ~T() { id = 0; } };
int first(void) { T t; int held = t.id; return held; }
int main(void) { return first(); }
"""

    def test_a_destructor_stays_in_its_own_function(self) -> None:
        out = translate(self._TWO, "t.cpp")
        first = out[out.index("int first"):out.index("int main")]
        self.assertIn("T__dtor(&t);", first)
        self.assertNotIn("T__dtor", out[out.index("int main"):])

    def test_a_class_typed_parameter_can_be_called_on(self) -> None:
        # Declared in the head and used in the body, and the body is all the
        # rewriter is handed.
        source = """class I { public: int a; I() { a = 1; } int get() { return a; } };
int viaPointer(I *p) { return p->get(); }
int main(void) { I i; return viaPointer(&i); }
"""
        self.assertIn("I__get(p)", translate(source, "p.cpp"))


class PlainStructs(unittest.TestCase):
    def test_a_bare_struct_name_is_a_type_in_c_too(self) -> None:
        """`Plain p;` is C++ and a syntax error in C.

        The struct itself is left exactly as written - it is C already - but
        the name still has to work, which is what the typedef is for.
        """

        source = """struct Plain { int f; };
class K { public: int n; K() { n = 1; } };
int main(void) { Plain p; p.f = 9; K k; return p.f + k.n; }
"""
        out = translate(source, "s.cpp")
        self.assertIn("typedef struct Plain Plain;", out)
        self.assertIn("struct Plain { int f; };", out)

    def test_a_struct_holding_a_class_is_emitted_after_it(self) -> None:
        """`struct Config { string name; };` is not plainly C after all.

        A body with no method of its own went out above the classes exactly as
        written, so one holding a class named a type C had not reached yet and
        the member had an incomplete type. Holding a class is not C anyway:
        that member has to be constructed and destroyed, and neither happens
        to a struct emitted untouched.
        """

        source = """class Res { public: int n; Res() { n = 1; } ~Res() { n = 0; } };
struct Holder { Res r; };
int main(void) { Holder h; return h.r.n; }
"""
        out = translate(source, "h.cpp")
        self.assertLess(out.index("struct Res {"), out.index("struct Holder {"))
        self.assertIn("Res__dtor(&this->r)", out)

    def test_a_struct_holding_a_class_by_pointer_stays_plain(self) -> None:
        """A pointer needs no complete type, so nothing has moved.

        Two structs that name each other can only do it through pointers, and
        reading the body for the name alone would have taken the second one
        out of C for a member C is perfectly happy with.
        """

        source = """class Res { public: int n; Res() { n = 1; } ~Res() { n = 0; } };
struct Ref { Res *held; int tag; };
int main(void) { Res r; Ref f; f.held = &r; f.tag = 2; return f.held->n; }
"""
        out = translate(source, "r.cpp")
        self.assertIn("struct Ref { Res *held; int tag; };", out)

    def test_the_struct_keyword_still_names_an_object_taken_by_value(self) -> None:
        """`struct Point p` and `const Point p` name a Point too.

        Read as though a type were always one word, neither reached the pass
        that turns a by-value object into the pointer it travels as, so the
        parameter kept its struct type and the call was refused with a
        message about the argument rather than about the spelling.
        """

        out = translate(
            "struct Point { int x; int y; };\n"
            "static int sum(struct Point a, const Point b) {"
            " return a.x + b.y; }\n"
            "int main() { Point p; p.x = 1; p.y = 2; return sum(p, p); }\n",
            "k.cpp",
        )
        self.assertIn("__by_value_a", out)
        self.assertIn("__by_value_b", out)
        self.assertIn("sum(&p, &p)", out)

    def test_a_value_return_from_a_function_taking_nothing(self) -> None:
        """`Point make(void)` says it takes nothing, and the hidden pointer
        written in front of that word left `(struct Point *__ret, void)` -
        a parameter of type void, which is not C."""

        out = translate(
            "struct Point { int x; int y; };\n"
            "static Point make(void) { Point r; r.x = 1; r.y = 2; return r; }\n"
            "int main() { Point p = make(); return p.x; }\n",
            "v.cpp",
        )
        self.assertIn("void make(struct Point *__ret)", out)
        self.assertNotIn("__ret,void", out.replace(" ", ""))

    def test_a_prototype_says_what_the_definition_says(self) -> None:
        """A prototype spelled with `static`, or with the `struct` keyword,
        was passed over - so it kept its struct return while the definition
        became a hidden pointer, and the two disagreed."""

        out = translate(
            "struct Point { int x; int y; };\n"
            "static struct Point make(void);\n"
            "int main() { Point p = make(); return p.x; }\n"
            "static struct Point make(void) { Point r; r.x = 1; r.y = 2; return r; }\n",
            "p.cpp",
        )
        self.assertIn("void make(struct Point *__ret);", out)

    def test_a_copy_spelled_with_the_struct_keyword(self) -> None:
        """The rewrite spells a `struct` of its own, so one the author had
        already written came out as `struct struct Point b;`."""

        out = translate(
            "struct Point { int x; int y; };\n"
            "int main() { Point a; a.x = 1; a.y = 2;"
            " struct Point b = a; return b.x; }\n",
            "c.cpp",
        )
        self.assertNotIn("struct struct", out)


class OpaqueTypes(unittest.TestCase):
    """A name declared here and defined somewhere this file never sees.

    The PIMPL spelling, and every C handle a header hands out. Only pointers
    to it are ever written, which is all C++ asks for - and all C asks for
    too, once it has been told the name is a type at all.
    """

    def test_a_type_never_defined_here_keeps_its_name(self) -> None:
        """`Session *inside;` reached the C front end as a declaration of
        nothing, because the forward declaration that named the type had been
        dropped along with the ones that had a body below them."""

        out = translate(
            "class Session;\n"
            "struct Door { Session *inside; int tag; };\n"
            "int main(void) { Door d; d.inside = 0; d.tag = 1; return d.tag; }\n",
            "d.cpp",
        )
        self.assertIn("typedef struct Session Session;", out)
        self.assertNotIn("struct Session {", out)

    def test_a_forward_declaration_of_a_class_defined_here_still_goes(self) -> None:
        """The typedefs this emits already name it, so the line has no work."""

        out = translate(
            "class Later;\n"
            "class Later { public: int v; Later() { v = 4; } };\n"
            "int main(void) { Later l; return l.v; }\n",
            "l.cpp",
        )
        self.assertEqual(out.count("typedef struct Later Later;"), 1)

    def test_a_forward_declared_union_keeps_the_word_union(self) -> None:
        out = translate(
            "union Cell;\n"
            "struct Slot { Cell *held; };\n"
            "int main(void) { Slot s; s.held = 0; return 0; }\n",
            "c.cpp",
        )
        self.assertIn("typedef union Cell Cell;", out)

    def test_taking_it_apart_is_refused_rather_than_guessed(self) -> None:
        """Naming the type is not the same as knowing its shape. A `sizeof`
        or a member reach the C front end, which has the answer already."""

        with tempfile.TemporaryDirectory() as scratch:
            for body, complaint in (
                ("int main(void) { return (int)sizeof(Impl); }", "complete type"),
                ("int peek(Impl *p) { return p->v; }\n"
                 "int main(void) { return peek(0); }", "incomplete"),
                ("int main(void) { Impl one; return (int)(long)&one; }",
                 "incomplete"),
            ):
                source = Path(scratch) / "o.cpp"
                source.write_text(f"struct Impl;\n{body}\n", encoding="utf-8")
                with self.subTest(body=body):
                    with self.assertRaisesRegex(CCompileError, complaint):
                        compile_c_native(
                            source,
                            Path(scratch) / "o.bin",
                            target="darwin-arm64",
                            clean=True,
                        )


class AgainstARealCompiler(unittest.TestCase):
    """Each of these was found by building the same C++ with clang++ too.

    Reading the generated C says whether it is well formed. It cannot say
    whether it means the same thing, and every one of these compiled cleanly
    while meaning something else. `tools/cpp_differential.sh` is the harness;
    clang++ is the yardstick there, never a dependency of py2bin.
    """

    def test_a_literal_is_data_and_no_name_in_it_is_a_name(self) -> None:
        """`printf("outer\\n")` became `printf("outer\\this->n")`.

        The class has a member `n`, and `\\n` contains the letter. The program
        built and printed the wrong thing.
        """

        out = translate(
            'class O { public: int n; O() { n = 2; printf("outer\\n"); } };\n'
            "int main(void) { O o; return o.n; }\n",
            "o.cpp",
        )
        self.assertIn(r'printf("outer\n")', out)
        self.assertNotIn("this->n\"", out)

    def test_a_parameter_hides_the_member_it_is_named_after(self) -> None:
        """`int mix(int n) { return this->n + n; }` answered 200, not 105."""

        out = translate(
            "class C { public: int n; C() { n = 100; }\n"
            " int mix(int n) { return this->n + n; } };\n"
            "int main(void) { C c; return c.mix(5); }\n",
            "c.cpp",
        )
        self.assertIn("return this->n + n;", out)

    def test_a_format_string_does_not_hide_a_member(self) -> None:
        # `printf("n=%d a=%d")` contains `d a=`, which reads like a
        # declaration of `a` - hiding the member from its own method.
        out = translate(
            'class T { public: int a; T() { a = 2; }\n'
            ' void show() { printf("n=%d a=%d\\n", a, a); } };\n'
            "int main(void) { T t; t.show(); return 0; }\n",
            "t.cpp",
        )
        self.assertIn("this->a, this->a", out)

    def test_an_inherited_field_resolves_from_outside_the_class(self) -> None:
        # Methods followed the base chain from the start; fields did not.
        out = translate(
            "class B { public: int v; B() { v = 1; } };\n"
            "class D : public B { public: int w; D() { w = 2; } };\n"
            "int main(void) { D d; return d.v + d.w; }\n",
            "d.cpp",
        )
        self.assertIn("d.__base.v", out)

    def test_a_nested_block_is_its_own_scope(self) -> None:
        """The destructor landed at the end of the function, not the block.

        Which is both the wrong moment and, in C, a name that is not in scope
        there at all.
        """

        out = translate(
            "class R { public: int id; R() { id = 1; } ~R() { id = 0; } };\n"
            "int main(void) { { R r; int x = r.id; } return 0; }\n",
            "r.cpp",
        )
        inner = out[out.index("{ struct R r;"):out.index("return 0;")]
        self.assertIn("R__dtor(&r);", inner)

    def test_a_pointer_member_is_a_receiver(self) -> None:
        # `a.next->get()` stopped at the first hop.
        out = translate(
            "class N { public: int v; N *next; N() { v = 0; next = 0; }\n"
            " int get() { return v; } };\n"
            "int main(void) { N a; N b; a.next = &b; return a.next->get(); }\n",
            "n.cpp",
        )
        self.assertIn("N__get(a.next)", out)

    def test_a_member_object_is_a_receiver_from_outside(self) -> None:
        out = translate(
            "class A { public: int v; A() { v = 3; } int get() { return v; } };\n"
            "class B { public: A inner; B() { } };\n"
            "int main(void) { B b; return b.inner.get(); }\n",
            "b.cpp",
        )
        self.assertIn("A__get(&b.inner)", out)

    def test_an_array_inside_a_nested_block_is_still_an_array(self) -> None:
        # Blocks were rewritten before the enclosing scope was read, so a
        # `for` body did not know the array it indexes was one.
        out = translate(
            "class E { public: int n; E() { n = 2; } int get() { return n; } };\n"
            "int main(void) { E e[3]; int i; int t = 0;\n"
            " for (i = 0; i < 3; i++) { t = t + e[i].get(); }\n"
            " return t; }\n",
            "e.cpp",
        )
        self.assertIn("E__get(&e[i])", out)


class Namespaces(unittest.TestCase):
    """A namespace is scoping, and scoping is all it can be here.

    py2bin compiles one translation unit and has no linker, so there is
    nowhere for a second `helper` to live. Flattening is therefore the whole
    of what a namespace means - `N::thing` is `thing`, and
    `using namespace N;` is nothing at all - and the one thing flattening
    cannot survive is two of the same name, which is refused rather than
    resolved by whichever came last.
    """

    def test_a_namespace_is_removed_and_its_qualifier_with_it(self) -> None:
        out = translate(
            "namespace geom {\n"
            " class Point { public: int x; Point(int a) { x = a; } int get() { return x; } };\n"
            " int twice(int n) { return n * 2; }\n"
            "}\n"
            "int main(void) { geom::Point p(3); return p.get() + geom::twice(1); }\n",
            "g.cpp",
        )
        self.assertNotIn("namespace", out)
        self.assertNotIn("geom::", out)
        self.assertIn("Point__get(&p)", out)

    def test_a_class_inside_one_is_still_a_class(self) -> None:
        # Every pass looks for classes at the top level, so the wrapper has to
        # be gone before any of them runs.
        out = translate(
            "namespace n { class K { public: int v; K() { v = 1; } }; }\n"
            "int main(void) { n::K k; return k.v; }\n",
            "k.cpp",
        )
        self.assertIn("struct K {", out)
        self.assertIn("K__ctor", out)

    def test_using_namespace_becomes_nothing(self) -> None:
        out = translate(
            "namespace u { int f(void) { return 1; } }\n"
            "using namespace u;\n"
            "int main(void) { return f(); }\n",
            "u.cpp",
        )
        self.assertNotIn("using", out)

    def test_a_nested_namespace_owns_its_own_names(self) -> None:
        """Counting them twice looked like two namespaces declaring one class."""

        out = translate(
            "namespace outer { namespace inner {\n"
            " class D { public: int v; D() { v = 1; } };\n"
            "} }\n"
            "int main(void) { outer::inner::D d; return d.v; }\n",
            "d.cpp",
        )
        self.assertIn("struct D {", out)

    def test_an_anonymous_one_needs_no_name_to_flatten(self) -> None:
        out = translate(
            "namespace { class H { public: int v; H() { v = 5; } }; }\n"
            "int main(void) { H h; return h.v; }\n",
            "h.cpp",
        )
        self.assertIn("struct H {", out)

    def test_two_namespaces_declaring_the_same_name_are_refused(self) -> None:
        with self.assertRaisesRegex(CppTranslationError, "both declare"):
            translate(
                "namespace a { int helper(void) { return 1; } }\n"
                "namespace b { int helper(void) { return 2; } }\n"
                "int main(void) { return a::helper(); }\n",
                "c.cpp",
            )

    def test_two_namespaces_with_a_variable_of_one_name_are_refused(self) -> None:
        """The one clash the C front end below cannot see for itself.

        `int count;` in one and `int count = 5;` in the other are two
        variables in C++ and, once the wrappers are gone, a tentative
        definition and its definition in C - which is one variable. The
        program built and wrote both namespaces' state into the same word.
        """

        with self.assertRaisesRegex(CppTranslationError, "both declare 'count'"):
            translate(
                "namespace a { int count; }\n"
                "namespace b { int count = 5; }\n"
                "int main(void) { a::count = 1; return a::count + b::count; }\n",
                "v.cpp",
            )

    def test_a_variable_clashing_with_one_outside_is_its_own(self) -> None:
        # Once refused: C lets `int count;` stand beside `int count = 5;` and
        # means one variable by both. The namespace's is named for it now,
        # and the two are the two objects C++ says they are.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "int count;\n"
            "namespace a { int count = 5; }\n"
            "int main(void) { count = 1; printf(\"%d %d\\n\", count, a::count);"
            " a::count = 7; printf(\"%d %d\\n\", count, a::count); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1 5\n1 7\n")

    def test_a_local_inside_one_is_not_the_namespaces_own_name(self) -> None:
        """What a function calls its locals is nobody else's business.

        Read together with the namespace's own declarations, two namespaces
        whose functions each had an `int n;` looked like a clash, and a
        program clang++ builds was refused.
        """

        out = translate(
            "namespace a { int base = 1; int one(void) { int n = 2; return n; } }\n"
            "namespace b { int other = 3; int two(void) { int n = 4; return n; } }\n"
            "int main(void) { return a::one() + b::two() + a::base + b::other; }\n",
            "n.cpp",
        )
        self.assertIn("int base = 1;", out)
        self.assertIn("int other = 3;", out)

    def test_an_out_of_line_member_is_not_a_namespace_qualifier(self) -> None:
        """`::` spells both, and stripping the wrong one loses the method."""

        out = translate(
            "namespace lib { class M { public: int v; M(); int get(); };\n"
            " M::M() { v = 11; }\n int M::get() { return v; }\n}\n"
            "int main(void) { lib::M m; return m.get(); }\n",
            "m.cpp",
        )
        self.assertIn("static void M__ctor(struct M *this)", out)
        self.assertIn("static int M__get(struct M *this)", out)


class Overloads(unittest.TestCase):
    """C has one function per name, and C++ has as many as the arguments differ.

    They are told apart by how many arguments they take, which is the one
    thing a call site always shows.
    """

    def test_two_constructors_get_two_names(self) -> None:
        out = translate(
            "class N{public:int v;\n N(){v=0;}\n N(int a){v=a;}\n};\n"
            "int main(void){ N x; N y(5); return y.v; }",
            "t.cpp",
        )
        self.assertIn("N__ctor__0(struct N *this)", out)
        self.assertIn("N__ctor__1(struct N *this, int a)", out)
        # And the call sites pick by count, not by order of declaration.
        self.assertIn("N__ctor__0(&x)", out)
        self.assertIn("N__ctor__1(&y, 5)", out)

    def test_a_method_alone_keeps_its_plain_name(self) -> None:
        # A suffix on every method would make the C unreadable for no gain.
        out = translate(
            "class N{public:int v;\n N(){v=0;}\n int get(){return v;}};\n"
            "int main(void){ N x; return x.get(); }",
            "t.cpp",
        )
        self.assertIn("N__get(struct N *this)", out)
        self.assertNotIn("N__get__0", out)


class Heap(unittest.TestCase):
    def test_new_becomes_a_function_that_allocates_then_constructs(self) -> None:
        out = translate(
            "class N{public:int v;\n N(int a){v=a;}};\n"
            "int main(void){ N *p = new N(3); delete p; return 0; }",
            "t.cpp",
        )
        self.assertIn("malloc(sizeof(struct N))", out)
        self.assertIn("N__delete(p);", out)
        # The allocator comes with it, so `new` works without <stdlib.h>.
        self.assertIn("#include <stdlib.h>", out)

    def test_a_file_that_never_allocates_gets_no_allocator(self) -> None:
        out = translate(
            "class N{public:int v;\n N(){v=1;}};\nint main(void){ N a; return a.v; }",
            "t.cpp",
        )
        self.assertNotIn("stdlib.h", out)
        self.assertNotIn("N__new", out)

    def test_delete_array_runs_one_destructor_per_element(self) -> None:
        out = translate(
            "class N{public:int v;\n N(){v=1;}\n ~N(){v=0;}};\n"
            "int main(void){ N *p = new N[4]; delete[] p; return 0; }",
            "t.cpp",
        )
        # The count is written in front of the block, because C++ asks for
        # every element to be destroyed and nothing else records how many.
        self.assertIn("*(unsigned long *)__block = __n;", out)
        self.assertIn("N__delete_array(p);", out)


class Virtual(unittest.TestCase):
    def test_a_polymorphic_class_carries_a_table_pointer(self) -> None:
        out = translate(
            "class A{public: virtual int f(){return 1;}};\n"
            "class B : public A{public: int f(){return 2;}};\n"
            "int main(void){ B b; A *p = &b; return p->f(); }",
            "t.cpp",
        )
        self.assertIn("void **__vptr;", out)
        self.assertIn("A__vtable", out)
        self.assertIn("B__vtable", out)
        # The call reads the slot rather than naming a function.
        self.assertIn("__vptr[0]", out)

    def test_the_derived_table_keeps_the_base_ordering(self) -> None:
        """A base pointer reads slot 1 expecting the base's second virtual.

        A derived class may add to the table and may replace what is in it,
        but may not move anything: the caller holding a base pointer has no
        way to know it is looking at a derived object.
        """

        out = translate(
            "class A{public: virtual int f(){return 1;} virtual int g(){return 2;}};\n"
            "class B : public A{public: int g(){return 3;} virtual int h(){return 4;}};\n"
            "int main(void){ B b; return b.g(); }",
            "t.cpp",
        )
        table = [line for line in out.splitlines() if "B__vtable" in line][0]
        self.assertIn("A__f", table.split("{")[1].split(",")[0])
        self.assertIn("B__g", table.split(",")[1])
        self.assertIn("B__h", table.split(",")[2])

    def test_a_non_polymorphic_class_carries_nothing(self) -> None:
        out = translate(
            "class A{public:int x;\n A(){x=1;}\n int f(){return x;}};\n"
            "int main(void){ A a; return a.f(); }",
            "t.cpp",
        )
        self.assertNotIn("__vptr", out)
        self.assertNotIn("vtable", out)

    def test_only_the_root_stores_the_pointer(self) -> None:
        # Two pointers in one object would leave the wrong one at the front.
        out = translate(
            "class A{public: virtual int f(){return 1;}};\n"
            "class B : public A{public: int f(){return 2;}};\n"
            "class C : public B{public: int f(){return 3;}};\n"
            "int main(void){ C c; return c.f(); }",
            "t.cpp",
        )
        self.assertEqual(out.count("void **__vptr;"), 1)


class References(unittest.TestCase):
    def test_a_reference_parameter_becomes_a_pointer_on_both_sides(self) -> None:
        out = translate(
            "class B{public:int v;\n B(){v=1;}};\n"
            "void bump(B &b){ b.v = b.v + 1; }\n"
            "int main(void){ B a; bump(a); return a.v; }",
            "t.cpp",
        )
        self.assertIn("void bump(struct B *b)", out)
        self.assertIn("b->v = b->v + 1", out)
        self.assertIn("bump(&a)", out)

    def test_a_reference_to_a_number_is_dereferenced_at_each_use(self) -> None:
        out = translate(
            "void swap(int &a, int &b){ int t = a; a = b; b = t; }\n"
            "int main(void){ int x = 1, y = 2; swap(x, y); return x; }",
            "t.cpp",
        )
        self.assertIn("void swap(int *a, int *b)", out)
        self.assertIn("(*a) = (*b);", out)
        self.assertIn("swap(&x, &y)", out)

    def test_the_binding_itself_is_not_dereferenced(self) -> None:
        """`int &r = v;` declares the pointer; every other use follows it."""

        out = translate(
            "int main(void){ int v = 1; int &r = v; r = r + 1; return v; }",
            "t.cpp",
        )
        self.assertIn("int *r = &(v);", out)
        self.assertIn("(*r) = (*r) + 1;", out)
        self.assertNotIn("(*r) = &", out)


class Templates(unittest.TestCase):
    """A template is a pattern, so it becomes one copy per set of arguments.

    The copies are named after what they were made from, which is what makes
    the C readable: `Box__int` rather than a hash.
    """

    def test_a_class_template_becomes_one_class_per_argument(self) -> None:
        out = translate(
            "template<typename T>\nclass Box{public: T v;\n Box(){v=0;}\n"
            " T get(){return v;}};\n"
            "int main(void){ Box<int> a; Box<double> b; return a.get(); }",
            "t.cpp",
        )
        self.assertIn("struct Box__int", out)
        self.assertIn("struct Box__double", out)
        self.assertIn("int Box__int__get(struct Box__int *this)", out)
        self.assertIn("double Box__double__get(struct Box__double *this)", out)
        # The pattern itself is not code and must not survive into the C.
        self.assertNotIn("template", out)

    def test_one_copy_however_many_times_it_is_asked_for(self) -> None:
        out = translate(
            "template<typename T>\nclass Box{public: T v;\n Box(){v=0;}};\n"
            "int main(void){ Box<int> a; Box<int> b; Box<int> c; return 0; }",
            "t.cpp",
        )
        self.assertEqual(out.count("struct Box__int {"), 1)

    def test_a_function_template_deduces_from_a_literal(self) -> None:
        out = translate(
            "template<typename T>\nT twice(T v){ return v + v; }\n"
            "int main(void){ return twice(5) + (int)twice(2.5); }",
            "t.cpp",
        )
        self.assertIn("int twice__int(int v)", out)
        self.assertIn("double twice__double(double v)", out)
        self.assertIn("twice__int(5)", out)

    def test_a_call_it_cannot_read_is_refused_with_the_spelling_that_works(
        self,
    ) -> None:
        """Guessing here would compile the wrong copy and run.

        Deduction covers literals and variables it can see declared. Anything
        else is refused, and the message says to write the argument out.
        """

        with self.assertRaises(CppTranslationError) as caught:
            translate(
                "template<typename T>\nT twice(T v){ return v + v; }\n"
                "int main(void){ return twice(pick()); }",
                "t.cpp",
            )
        self.assertIn("twice<type>", str(caught.exception))

    def test_a_prototype_says_what_a_call_answers(self) -> None:
        """A declaration says the same thing a definition does.

        `int pick(void);` is how C++ writes a function whose body is
        elsewhere, and deduction reads it the same way it reads a definition -
        it used to refuse this, which is not something C++ does.
        """

        out = translate(
            "template<typename T>\nT twice(T v){ return v + v; }\n"
            "int pick(void);\n"
            "int main(void){ return twice(pick()); }",
            "t.cpp",
        )
        self.assertIn("twice__int", out)


class ComHeaders(unittest.TestCase):
    """py2bin's own `<unknwn.h>`, because nobody publishes one.

    Every open implementation of the Windows API generates `unknwn.h` from an
    `.idl` at build time, and the vendor's own ships inside a toolchain - so
    there is no file to fetch. What COM *is* is a struct whose first member
    points at a table of function pointers, which is what py2bin lays a class
    with virtual methods out as, so the header says that in C++.
    """

    def test_an_interface_derives_from_it_and_dispatches(self) -> None:
        out = with_headers(
            "#include <unknwn.h>\n"
            "class ICounter : public IUnknown {\n"
            "public: virtual HRESULT Next(int *out) = 0; };\n"
            "class Counter : public ICounter {\n"
            "public: unsigned long refs; int value;\n"
            "  Counter() { refs = 1; value = 0; }\n"
            "  HRESULT QueryInterface(REFIID riid, void **object)"
            " { *object = this; return S_OK; }\n"
            "  unsigned long AddRef() { refs = refs + 1; return refs; }\n"
            "  unsigned long Release() { refs = refs - 1; return refs; }\n"
            "  HRESULT Next(int *out) { value = value + 1; *out = value;"
            " return S_OK; } };\n"
            "int main(){ Counter c; ICounter *p = &c; int got = 0;\n"
            "  p->Next(&got); return got; }\n"
        )
        # The interface's own table, and a call that goes through it.
        self.assertIn("Counter__vtable", out)
        self.assertIn("__vptr", out)
        # HRESULT and GUID are asked for rather than written out again: they
        # are <wtypes.h>'s, and py2bin's own <unknwn.h> declaring them too
        # made the same names against two different structs for any program
        # reaching both. A guard would not answer it - the translator moves
        # every directive to the top, so a `#ifndef` around a declaration
        # ends up above what it was meant to guard.
        self.assertIn("#include <wtypes.h>", out)
        self.assertNotIn("typedef long HRESULT;", out)
        self.assertLess(out.index("#include <wtypes.h>"), out.index("HRESULT Counter"))

    def test_the_header_is_pasted_before_the_translation(self) -> None:
        """It has to be: the translator reads classes, and the C preprocessor
        runs after it - so a class declared in a preprocessor header would be
        invisible to the very pass that needs it.
        """

        from py2bin.cpp_frontend import _BUILTIN_CPP_HEADERS

        self.assertIn("unknwn.h", _BUILTIN_CPP_HEADERS)
        self.assertIn("class IUnknown", _BUILTIN_CPP_HEADERS["unknwn.h"])


class OverloadsByType(unittest.TestCase):
    """Where two overloads take the same number, the types decide.

    The type of a literal is what it is written as; the type of a name is
    read from where it was declared. Anything else is refused, because the
    alternative is compiling the wrong one and running.
    """

    def test_the_same_count_is_told_apart_by_the_types(self) -> None:
        out = translate(
            "class L{public:int n;\n L(){n=0;}\n"
            " int show(int v){return v;}\n"
            " int show(const char *s){return s[0];}};\n"
            'int main(void){ L l; return l.show(1) + l.show("a"); }',
            "t.cpp",
        )
        self.assertIn("L__show__1__int(struct L *this, int v)", out)
        self.assertIn("L__show__1__char_p(struct L *this, const char *s)", out)
        self.assertIn("L__show__1__int(&l, 1)", out)
        self.assertIn('L__show__1__char_p(&l, "a")', out)

    def test_a_name_is_looked_up_where_it_was_declared(self) -> None:
        out = translate(
            "class L{public:int n;\n L(){n=0;}\n"
            " int show(int v){return v;}\n"
            " int show(double v){return (int)v;}};\n"
            "int main(void){ L l; double d = 1.5; return l.show(d); }",
            "t.cpp",
        )
        self.assertIn("L__show__1__double(&l, d)", out)

    def test_one_it_cannot_choose_between_is_refused(self) -> None:
        with self.assertRaises(CppTranslationError) as caught:
            translate(
                "class L{public:int n;\n L(){n=0;}\n"
                " int show(int v){return v;}\n"
                " int show(double v){return (int)v;}};\n"
                "int main(void){ L l; return l.show(pick()); }",
                "t.cpp",
            )
        self.assertIn("cannot tell which is meant", str(caught.exception))

    def test_a_prototype_is_enough_to_choose_between_them(self) -> None:
        out = translate(
            "int pick(void);\n"
            "class L{public:int n;\n L(){n=0;}\n"
            " int show(int v){return v;}\n"
            " int show(double v){return (int)v;}};\n"
            "int main(void){ L l; return l.show(pick()); }",
            "t.cpp",
        )
        self.assertIn("L__show__1__int", out)


class FileScopeObjects(unittest.TestCase):
    def test_a_global_object_is_in_scope_in_every_function(self) -> None:
        out = translate(
            "class C{public:int n;\n C(){n=0;}\n int bump(){n=n+1;return n;}};\n"
            "C shared;\n"
            "int use(void){ return shared.bump(); }\n"
            "int main(void){ return use(); }",
            "t.cpp",
        )
        self.assertIn("C__bump(&shared)", out)

    def test_its_constructor_runs_before_anything_else(self) -> None:
        """C++ builds them before `main`, and C has no place to put that.

        The first thing `main` does is what C++ had already done, which is the
        closest a translation to C can get without inventing a startup hook.
        """

        out = translate(
            "class C{public:int n;\n C(){n=7;}};\nC shared;\n"
            "int main(void){ return shared.n; }",
            "t.cpp",
        )
        entry = out[out.index("int main"):]
        self.assertIn("C__ctor(&shared);", entry.split("\n")[0])


class Streams(unittest.TestCase):
    def test_a_chain_becomes_one_call_around_another(self) -> None:
        """`cout << a << b` is two calls, and the second is called on the first.

        The generic operator rewriter wants a name on the left, and after the
        first `<<` there is a call there instead - so the chain is read whole.
        """

        out = translate(
            'class S{public:int f;\n S(){f=1;}\n S &operator<<(int v){return *this;}\n'
            ' S &operator<<(const char *v){return *this;}};\n'
            'S out;\nint main(void){ out << "a" << 2; return 0; }',
            "t.cpp",
        )
        self.assertIn("S__op_shl__1__char_p(&out,", out)
        self.assertIn("S__op_shl__1__int(", out)
        # The inner call's result is the outer call's receiver: each `<<`
        # hands the stream back as the address its reference became, so the
        # next one takes it directly and nothing is dereferenced in between.
        self.assertIn('S__op_shl__1__int(S__op_shl__1__char_p(&out, "a"), 2)', out)


class Exceptions(unittest.TestCase):
    """No unwinder, so the propagation is written out where it happens.

    A `throw` sets a flag and returns; every caller tests the flag right
    after the call. That is exact as long as the test lands where the call
    did, which is why a statement holding one is split.
    """

    def test_a_throw_sets_the_flag_and_leaves(self) -> None:
        out = translate(
            "int risky(int n){ if (n < 0) throw 7; return n; }\n"
            "int main(void){ try { return risky(-1); } catch (int e) { return e; } }",
            "t.cpp",
        )
        self.assertIn("__py2bin_thrown = 1", out)
        # A word wide enough for an address on every target: `long` is half
        # of one on Windows.
        self.assertIn("__py2bin_in_flight = (long long)(7)", out)
        # And the caller looks, immediately after the call.
        self.assertIn("if (__py2bin_thrown)", out)

    def test_the_handler_is_reached_by_a_jump_from_where_it_happened(self) -> None:
        out = translate(
            "int risky(int n){ if (n < 0) throw 7; return n; }\n"
            "int main(void){ try { risky(-1); } catch (int e) { return e; } return 0; }",
            "t.cpp",
        )
        self.assertIn("goto __py2bin_catch_1;", out)
        self.assertIn("__py2bin_catch_1: ;", out)
        self.assertIn("int e = (int)__py2bin_in_flight;", out)
        # The handler is jumped over when nothing was thrown.
        self.assertIn("goto __py2bin_done_1;", out)

    def test_a_file_that_never_throws_declares_no_state(self) -> None:
        out = translate("int main(void){ return 0; }", "t.cpp")
        self.assertNotIn("__py2bin_thrown", out)

    def test_a_call_behind_a_short_circuit_is_refused(self) -> None:
        """Splitting it would run it when C++ says it must not.

        `a() || b()` runs `b` only if `a` was false. Lifting `b` to its own
        statement runs it always, which is a different program - so this says
        so instead of quietly writing one.
        """

        with self.assertRaises(CppTranslationError) as caught:
            translate(
                "int risky(int n){ if (n < 0) throw 1; return n; }\n"
                "int main(void){ if (1 || risky(-1)) { return 0; } return 1; }",
                "t.cpp",
            )
        self.assertIn("&&", str(caught.exception))


class Destructors(unittest.TestCase):
    def test_a_return_inside_a_block_destroys_the_scopes_around_it(self) -> None:
        """It leaves the function, not just the block it is written in.

        Only the block's own objects were destroyed, so an object made in the
        function and returned from inside an `if` was never destroyed at all.
        """

        out = translate(
            "class R{public:int n;\n R(){n=1;}\n ~R(){n=0;}};\n"
            "int f(int k){ R r; if (k) { return 1; } return 2; }",
            "t.cpp",
        )
        body = out[out.index("int f("):]
        first = body[: body.index("return 1;")]
        self.assertIn("R__dtor(&r);", first)

    def test_an_aggregate_initialiser_is_still_an_object(self) -> None:
        """`Pair p = { { 5 }, 7 };` needs no rewriting, and got none.

        Being rewritten is how every other declaration form ended up on the
        list the scope destroys on the way out. C spells an aggregate the
        same way C++ does, so this one went past untouched - and the member
        with the destructor was simply abandoned.
        """

        out = translate(
            "class Res { public: int n; ~Res() { n = 0; } };\n"
            "struct Pair { Res r; int tag; };\n"
            "int main(void) { Pair p = { { 5 }, 7 }; int k = p.tag;"
            " return k; }\n",
            "p.cpp",
        )
        self.assertIn("Pair__dtor(&p); return", out)

    _IN_A_LOOP = """class R {
public:
    int n;
    R() { n = 1; }
    ~R() { n = 0; }
};
int main(void) {
    for (int i = 0; i < 3; i++) {
        R r;
        switch (i) {
            case 1:
                continue;
            case 2:
                break;
            default:
                r.n = i;
        }
    }
    return 0;
}
"""

    def test_a_continue_inside_a_switch_destroys_what_the_loop_declared(
        self,
    ) -> None:
        """A switch is where a `break` stops, and not where a `continue` does.

        Read as the boundary for both jumps, the switch kept the `continue`
        from reaching the object the loop's body declared above it: nothing
        destroyed `r` on that path, so a destructor that counts was one
        short - a leak, and an answer clang++ did not give.
        """

        out = translate(self._IN_A_LOOP, "r.cpp")
        self.assertIn("R__dtor(&r); continue;", out)
        # The `break` leaves the switch and nothing more; `r` lives on to the
        # end of the loop's body, where its one other destructor call is.
        self.assertRegex(out, r"case 2:\s*\{?\s*break;")
        self.assertEqual(out.count("R__dtor(&r);"), 2)

    def test_a_continue_inside_an_if_inside_a_switch_reaches_the_loop(
        self,
    ) -> None:
        # One scope further in: the walk outward has to pass the switch's
        # boundary and stop at the loop's.
        source = self._IN_A_LOOP.replace(
            "case 1:\n                continue;",
            "case 1:\n                if (r.n) { continue; }\n                break;",
        )
        out = translate(source, "r.cpp")
        self.assertRegex(out, r"if \(r\.n\)\s*\{\s*R__dtor\(&r\); continue;\s*\}")
        self.assertEqual(out.count("R__dtor(&r);"), 2)

    def test_a_continue_leaves_the_inner_loop_only(self) -> None:
        source = """class R { public: int n; R() { n = 1; } ~R() { n = 0; } };
int main(void) {
    for (int i = 0; i < 3; i++) {
        R outer;
        for (int j = 0; j < 3; j++) {
            R inner;
            switch (j) {
                case 1:
                    continue;
                default:
                    inner.n = j;
            }
        }
    }
    return 0;
}
"""
        out = translate(source, "r.cpp")
        self.assertIn("R__dtor(&inner); continue;", out)
        self.assertNotIn("R__dtor(&outer); continue;", out)
        self.assertEqual(out.count("R__dtor(&outer);"), 1)

    def test_every_object_the_loop_declared_dies_at_a_jump_inside_an_if(
        self,
    ) -> None:
        """`R a; R b; if (x) break;` destroyed `b` and left `a`.

        The walk outward stopped at the first entry that belonged to the
        loop's body, which is the last object it declared. The boundary is
        the body, not any one object in it - and the objects come apart in
        reverse of their declaration.
        """

        source = """class R { public: int n; R() { n = 1; } ~R() { n = 0; } };
int main(void) {
    for (int i = 0; i < 3; i++) {
        R a;
        R b;
        if (i == 1) { break; }
        if (i == 2) { continue; }
    }
    return 0;
}
"""
        out = translate(source, "r.cpp")
        self.assertIn("R__dtor(&b); R__dtor(&a); break;", out)
        self.assertIn("R__dtor(&b); R__dtor(&a); continue;", out)



class TypedefsThisStageWrites(unittest.TestCase):
    """A typedef py2bin writes goes below whatever the author's it names."""

    _SOURCE = (
        "#include <cstdio>\n"
        "typedef int (*Op)(int, int);\n"
        "static int add(int a, int b) { return a + b; }\n"
        "static Op pick(int w) { return add; }\n"
        "int main() { Op (*p2)(int) = pick; "
        'printf("%d\\n", p2(0)(3, 4)); return 0; }\n'
    )

    def test_a_written_typedef_comes_after_the_one_it_names(self) -> None:
        """`typedef Op (*__py2bin_fn_pick)(int w);` above `Op` was not C.

        Every typedef this stage writes went to the top of the file. One
        naming a typedef the author wrote stood above it, and the C compiler
        refused the file at a line nobody wrote: `Op (*p2)(int) = pick;` in
        the program became "expected a type name, found 'Op'".
        """

        out = translate(self._SOURCE, "t.cpp")
        author = out.index("typedef int (*Op)(int, int);")
        written = out.index("typedef Op (*__py2bin_fn_pick)")
        self.assertLess(author, written)

    def test_one_naming_nothing_of_the_author_s_stays_at_the_top(self) -> None:
        # `add` takes and answers plain ints, so its own typedef names no
        # type this file declares and has nowhere it has to go.
        out = translate(self._SOURCE, "t.cpp")
        self.assertLess(
            out.index("typedef int (*__py2bin_fn_add)"),
            out.index("typedef int (*Op)(int, int);"),
        )

    def test_it_goes_after_what_it_names_and_no_further(self) -> None:
        """Directly after the last typedef it spells, not after them all.

        `__py2bin_fn_pick` names `Op` and nothing else, so `Picker` - which
        is written between them in the author's file - may stand below it.
        Pushing every written typedef to the bottom would be as wrong in the
        other direction: one is needed above the first use of the function
        whose type it is.
        """

        out = translate(
            "#include <cstdio>\n"
            "typedef int (*Op)(int, int);\n"
            "typedef Op (*Picker)(int);\n"
            "static int add(int a, int b) { return a + b; }\n"
            "static Op pick(int w) { return add; }\n"
            "int main() { Picker P = pick; "
            'printf("%d\\n", P(0)(3, 4)); return 0; }\n',
            "t.cpp",
        )
        self.assertLess(
            out.index("typedef int (*Op)(int, int);"),
            out.index("typedef Op (*__py2bin_fn_pick)"),
        )
        self.assertIn("typedef Op (*Picker)(int);", out)

    def test_a_template_copy_goes_below_the_type_it_takes(self) -> None:
        """The copy was written before the typedef it names existed.

        Templates are expanded first, and a copy taking a function by its
        own type names a typedef the naming pass writes afterwards. Each
        pass placed what it wrote after the author's declarations only, so
        the copy stood above its type and the C stage refused the file at a
        line nobody wrote.
        """

        out = translate(
            "#include <cstdio>\n"
            "typedef int (*Op)(int, int);\n"
            "static int add(int a, int b) { return a + b; }\n"
            "static Op pick(int w) { return add; }\n"
            "template<class F> int call(F f, int w) { return f(w)(5, 6); }\n"
            'int main() { printf("%d\\n", call(pick, 0)); return 0; }\n',
            "t.cpp",
        )
        self.assertLess(
            out.index("typedef Op (*__py2bin_fn_pick)"),
            out.index("call__py2bin_fn_pick("),
        )


class BracedMembers(unittest.TestCase):
    """C++11's brace initialiser where a data member is declared."""

    def test_a_member_given_braces_is_a_member_and_not_a_method(self) -> None:
        """`std::atomic<bool> running_{false};` stopped the build.

        The class reader met the brace before the semicolon and handed the
        declaration to the method reader, which asked what `running_`
        returns and said it could not read the member - the error the user
        reported. The brace opens a value, not a body.
        """

        out = translate(
            "class B { public: int n_{7}; double r_{2.5}; "
            "int get() { return n_; } };\n"
            "int main(void) { B b; return b.get(); }\n",
            "b.cpp",
        )
        self.assertIn("int n_;", out)
        self.assertIn("double r_;", out)
        self.assertIn("int __py2bin_init_n_ = {7}; this->n_ = __py2bin_init_n_;", out)
        self.assertIn("double __py2bin_init_r_ = {2.5}; this->r_ = __py2bin_init_r_;", out)

    def test_a_member_of_a_class_with_a_constructor_is_built_with_the_braces(
        self,
    ) -> None:
        # `Range range_{3, 10};` is that constructor called with those two,
        # exactly as an initialiser list saying `: range_(3, 10)` would be.
        out = translate(
            "class R { public: int lo; int hi; R(int a, int b) { lo = a; hi = b; } };\n"
            "class B { public: R r_{3, 10}; int span() { return r_.hi - r_.lo; } };\n"
            "int main(void) { B b; return b.span(); }\n",
            "b.cpp",
        )
        self.assertRegex(out, r"R__ctor\w*\(&this->r_, 3, 10\)")

    def test_a_member_written_where_a_local_would_become_pushes_stays_a_member(
        self,
    ) -> None:
        """A class body has no room for a statement.

        `std::vector<int> v_{1, 2};` written as a local becomes the object
        and two `push_back` calls. Applied to a member, the pushes landed
        inside the class body, where they read as member functions returning
        nothing - and the member itself was gone from the struct, so every
        offset below it moved with nothing said.
        """

        out = translate(
            "class V { public: int n; void push_back(int v) { n = n + v; } "
            "V() { n = 0; } };\n"
            "class B { public: V v_{1, 2}; int total() { return v_.n; } };\n"
            "int main(void) { B b; return b.total(); }\n",
            "b.cpp",
        )
        # The pushes belong in the constructor, below the member's own
        # build, and the member itself stays in the struct.
        self.assertIn("    V v_;", out)
        self.assertIn(
            "V__ctor(&this->v_); V__push_back(&this->v_, 1);"
            " V__push_back(&this->v_, 2);",
            out,
        )

    def test_a_member_declaration_that_runs_on_is_refused_by_name(self) -> None:
        with self.assertRaises(CppTranslationError) as caught:
            translate(
                "class B { public: int x_{1}, y_{2}; };\n"
                "int main(void) { B b; return 0; }\n",
                "b.cpp",
            )
        self.assertIn("brace initialiser", str(caught.exception))

    def test_a_class_with_only_member_values_gets_the_constructor_that_applies_them(
        self,
    ) -> None:
        # Nobody wrote a constructor, so C++ writes one; without it there was
        # nowhere to apply the values and the members held whatever the stack
        # did - a program that runs and is wrong.
        out = translate(
            "class B { public: int n_{7}; };\n"
            "int main(void) { B b; return b.n_; }\n",
            "b.cpp",
        )
        self.assertIn("this->n_ = __py2bin_init_n_;", out)
        self.assertIn("B__ctor", out)


class ThrownObjects(unittest.TestCase):
    def test_an_object_is_copied_to_the_heap_and_the_flag_carries_its_address(
        self,
    ) -> None:
        """A word cannot hold a struct, and the frame that threw it is gone.

        So a copy outlives the frame, which is what an exception object is.
        """

        out = translate(
            "class Err{public:int code;\n Err(){code=5;}};\n"
            "int f(void){ Err e; throw e; }\n"
            "int main(void){ try { f(); } catch (Err e) { return e.code; } return 0; }",
            "t.cpp",
        )
        self.assertIn("malloc(sizeof(struct Err))", out)
        self.assertIn("__py2bin_in_flight = (long long)__py2bin_raised", out)
        # And the handler gets a copy of it, built from what is in flight.
        self.assertIn(
            "struct Err e; __py2bin_copy_into(&e, (Err *)__py2bin_in_flight);", out
        )

    def test_a_number_still_goes_in_the_word_itself(self) -> None:
        out = translate(
            "int f(void){ throw 7; }\n"
            "int main(void){ try { f(); } catch (int e) { return e; } return 0; }",
            "t.cpp",
        )
        self.assertIn("__py2bin_in_flight = (long long)(7)", out)
        self.assertNotIn("malloc", out)


class NestedTry(unittest.TestCase):
    def test_a_try_inside_a_try_gets_its_own_handler(self) -> None:
        out = translate(
            "int f(int n){ if (n < 0) throw 1; return n; }\n"
            "int main(void){\n"
            "  try { try { f(-1); } catch (int e) { throw 2; } }\n"
            "  catch (int e) { return e; }\n"
            "  return 0; }",
            "t.cpp",
        )
        self.assertIn("__py2bin_catch_1", out)
        self.assertIn("__py2bin_catch_2", out)

    def test_a_throw_in_a_handler_goes_outward(self) -> None:
        """A handler is not inside its own try, so it cannot catch itself."""

        out = translate(
            "int f(int n){ if (n < 0) throw 1; return n; }\n"
            "int main(void){\n"
            "  try { try { f(-1); } catch (int a) { throw 2; } }\n"
            "  catch (int b) { return b; }\n"
            "  return 0; }",
            "t.cpp",
        )
        inner = out[out.index("int a = "):]
        # The rethrow jumps to the outer handler, not back to the inner one.
        self.assertIn("goto __py2bin_catch_1;", inner.split("__py2bin_done_1")[0])


class Uncaught(unittest.TestCase):
    def test_one_that_reaches_the_end_of_main_stops_the_program(self) -> None:
        """C++ aborts. py2bin cannot raise a signal, so it exits non-zero.

        Running on as though nothing had happened - which is what a plain
        `return 0;` would do - is the one answer that is definitely wrong.
        """

        from py2bin.cpp_frontend import UNCAUGHT_STATUS

        out = translate(
            "int f(void){ throw 9; }\nint main(void){ f(); return 0; }", "t.cpp"
        )
        self.assertIn(f"return {UNCAUGHT_STATUS};", out)
        self.assertNotEqual(UNCAUGHT_STATUS, 0)


class Algorithm(unittest.TestCase):
    """<algorithm> is templates over pointers, which is what a contiguous
    iterator is. Its calls are also the hardest deduction in the language:
    `sort(v.begin(), v.end())` says nothing about the type anywhere."""

    def test_a_call_is_deduced_through_a_member_call(self) -> None:
        out = with_headers(
            "#include <vector>\n#include <algorithm>\n"
            "int main(void){ std::vector<int> v; v.push_back(1);"
            " std::sort(v.begin(), v.end()); return v[0]; }"
        )
        self.assertIn("sort__int(", out)
        self.assertNotIn("sort__int_p", out)

    def test_an_array_deduces_as_a_pointer_to_its_element(self) -> None:
        """`sort(raw, raw + 8)` is how half of all uses are written."""

        out = with_headers(
            "#include <algorithm>\n"
            "int main(void){ int raw[4]; std::sort(raw, raw + 4); return raw[0]; }",
        )
        self.assertIn("sort__int(", out)

    def test_a_template_calling_another_gets_both_copies(self) -> None:
        """`sort` calls `__introsort_lt`, from inside a copy the file never wrote.

        The expansion used to scan only the file, so a call inside a copy was
        left naming the pattern - which is not a function. And that copy calls
        `__sort3_lt` in turn, two copies away from anything the file wrote.
        """

        out = with_headers(
            "#include <algorithm>\n"
            "int main(void){ double d[4]; std::sort(d, d + 4); return 0; }",
        )
        self.assertIn("void __introsort_lt__double(", out)
        self.assertIn("int __sort3_lt__double(", out)
        self.assertNotIn("__introsort_lt__int", out)


class ThrownTemporaries(unittest.TestCase):
    def test_a_temporary_built_in_the_throw_is_allocated_and_constructed(
        self,
    ) -> None:
        """`throw std::runtime_error("x")` is how exceptions are thrown.

        `new` is exactly allocate-then-construct, which is what an exception
        object has to be: a copy that outlives the frame that threw it.
        """

        out = with_headers(
            "#include <stdexcept>\n"
            "int f(void){ throw std::runtime_error(\"bad\"); }\n"
            "int main(void){ try { f(); } catch (std::exception &e) "
            "{ return e.what()[0]; } return 0; }",
        )
        self.assertIn("runtime_error__new", out)
        self.assertIn("__py2bin_in_flight = (long long)__py2bin_raised", out)

    def test_catching_by_reference_binds_rather_than_copies(self) -> None:
        out = with_headers(
            "#include <stdexcept>\n"
            "int f(void){ throw std::runtime_error(\"bad\"); }\n"
            "int main(void){ try { f(); } catch (std::exception &e) "
            "{ return e.what()[0]; } return 0; }",
        )
        # A pointer to what is in flight, and the virtual call through it.
        self.assertIn("struct exception *e = &(*(exception *)__py2bin_in_flight)", out)

    def test_catching_a_base_by_value_slices_it(self) -> None:
        """C++ slices it, and so does py2bin now.

        The copy is the base's own, which writes the base's table: what the
        handler holds answers `what()` as a `std::exception`, as clang++'s
        does. It used to be refused, when a copy kept the table of what it
        was made from.
        """

        printed = _built_and_run(
            "#include <cstdio>\n#include <stdexcept>\n"
            "int f(void){ throw std::runtime_error(\"bad\"); }\n"
            "int main(void){ try { f(); } catch (std::exception e) "
            "{ printf(\"%s\\n\", e.what()); } return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "std::exception\n")

    def test_a_class_nothing_derives_from_may_be_caught_by_value(self) -> None:
        # Slicing a T to a T loses nothing, so the refusal above must not
        # fire on every catch of a class that happens to have a base.
        out = with_headers(
            "#include <stdexcept>\n"
            "int f(void){ throw std::out_of_range(\"z\"); }\n"
            "int main(void){ try { f(); } catch (std::out_of_range e) "
            "{ return 1; } return 0; }",
        )
        self.assertIn(
            "struct out_of_range e; __py2bin_copy_into(&e, "
            "(out_of_range *)__py2bin_in_flight);",
            out,
        )
        # A copy is an object of its own, and is destroyed on the way out -
        # and after it, what was thrown, which the handler held until now.
        self.assertIn(
            "out_of_range__dtor(&e); __py2bin_caught__dtor(&__py2bin_held); "
            "return 1;",
            out,
        )


class StatementOrder(unittest.TestCase):
    def test_a_hoisted_call_stays_after_the_try_it_follows(self) -> None:
        """The try's placeholder needed a `;` to be a statement of its own.

        Without it the try and the statement after it were one statement, so
        the call hoisted out of that statement was placed before the try and
        ran too early - visibly, in the order things printed.
        """

        out = translate(
            "int risky(int n){ if (n < 0) throw 1; return n; }\n"
            "int main(void){\n"
            "  try { risky(-1); } catch (int e) { return 1; }\n"
            "  return risky(7); }",
            "t.cpp",
        )
        body = out[out.index("int main"):]
        self.assertLess(
            body.index("__py2bin_catch_1"),
            body.index("= risky(7)"),
            "the call after the try was hoisted in front of it",
        )


class Filesystem(unittest.TestCase):
    """`path` is string work; the queries go to the platform.

    The split is not cosmetic: `#ifdef` is read by the C preprocessor, and the
    C++ translator runs before it - so a conditional written in a C++ header
    is still there when the translator reads the file, and it sees both
    branches. The platform half lives in a C header for that reason.
    """

    def test_the_platform_half_is_reached_through_c(self) -> None:
        out = with_headers(
            "#include <filesystem>\n"
            "int main(void){ std::filesystem::path p(\"/tmp\");"
            " return std::filesystem::exists(p); }"
        )
        self.assertIn("__py2bin_fs_exists", out)
        # And no conditional survives into the C++ the translator reads.
        self.assertNotIn("#ifdef _WIN32", out.split("int main")[0].split("path")[0])

    def test_a_namespace_alias_is_another_name_for_one(self) -> None:
        out = translate(
            "namespace deep { class T { public: int v; T(){v=3;} }; }\n"
            "namespace d = deep;\n"
            "int main(void){ d::T t; return t.v; }",
            "t.cpp",
        )
        self.assertIn("struct T t;", out)
        self.assertNotIn("namespace", out)


class ByValueFreeFunctions(unittest.TestCase):
    def test_a_class_taken_by_value_becomes_a_pointer_and_a_copy(self) -> None:
        """Methods did this from the start; free functions did not.

        `int twice(V v)` declared a struct parameter this backend cannot
        pass, and the call was refused with a type error rather than the
        missing feature it was.
        """

        out = translate(
            "class V{public:int n;\n V(){n=5;}\n int get(){return n;}};\n"
            "int twice(V v){ return v.get() * 2; }\n"
            "int main(void){ V a; return twice(a); }",
            "t.cpp",
        )
        self.assertIn("int twice(struct V *__by_value_v)", out)
        # Built as a copy of what arrived, not assigned over nothing: the C
        # stage makes it with the class's own copy where it has one.
        self.assertIn("__py2bin_copy_into(&v, __by_value_v);", out)
        self.assertIn("twice(&a)", out)


class ChainedValueReturns(unittest.TestCase):
    def test_a_call_on_a_returned_object_gets_a_temporary(self) -> None:
        """A value return writes through a hidden pointer and yields nothing.

        So its result is not something anything can be called on until there
        is somewhere for it to live. C++ calls that a temporary; this writes
        the temporary out, in the C++, before anything else reads the body.
        """

        out = translate(
            "class S{public:int n;\n S(){n=1;}\n S twin(){ S o; o.n=n*2; return o; }\n"
            " int get(){return n;}};\n"
            "int main(void){ S a; return a.twin().get(); }",
            "t.cpp",
        )
        self.assertIn("__py2bin_value_1", out)
        self.assertIn("S__twin(&a, &__py2bin_value_1)", out)
        self.assertIn("S__get(&__py2bin_value_1)", out)

    def test_the_declaration_form_still_needs_no_temporary(self) -> None:
        # `S c = a.twin();` already hands the callee the caller's own space.
        out = translate(
            "class S{public:int n;\n S(){n=1;}\n S twin(){ S o; return o; }};\n"
            "int main(void){ S a; S c = a.twin(); return c.n; }",
            "t.cpp",
        )
        self.assertNotIn("__py2bin_value", out)
        self.assertIn("struct S c; S__twin(&a, &c);", out)


class TemplateNamesakes(unittest.TestCase):
    def test_a_method_named_like_a_template_is_not_a_call_to_it(self) -> None:
        """<string> has a `find` method and <algorithm> has a `find` template.

        The method's own head reads exactly like a call to the template until
        you notice what follows the parentheses - a body, which no call has.
        """

        out = with_headers(
            "#include <string>\n#include <algorithm>\n"
            "int main(void){ std::string s; s.assign(\"abc\");"
            " return s.find('b'); }"
        )
        self.assertIn("string__find", out)


class CallOperator(unittest.TestCase):
    def test_operator_call_is_parsed_and_reached(self) -> None:
        """`int operator()(int x)` has two parameter lists as far as `find`
        is concerned, and the first one is the operator's own name."""

        out = translate(
            "class D{public: int operator()(int x){ return x*2; }};\n"
            "int main(void){ D d; return d(5); }",
            "t.cpp",
        )
        self.assertIn("D__op_call(struct D *this, int x)", out)
        self.assertIn("D__op_call(&d, 5)", out)


class Lambdas(unittest.TestCase):
    """A lambda is a class with a call operator and a member per capture.

    That is not an analogy - it is what the standard says one is, and writing
    it out is all this does.
    """

    def test_one_becomes_a_class_and_an_object_of_it(self) -> None:
        out = translate(
            "int main(void){ auto f = [](int x){ return x + 1; };"
            " return f(2); }",
            "t.cpp",
        )
        self.assertIn("__py2bin_lambda_1__op_call", out)
        # `auto f = <lambda>` names the object itself; nothing is copied.
        self.assertIn("struct __py2bin_lambda_1 f;", out)

    def test_a_capture_becomes_a_member_set_where_it_is_made(self) -> None:
        out = translate(
            "int main(void){ int base = 10;"
            " auto f = [base](int x){ return x + base; }; return f(1); }",
            "t.cpp",
        )
        self.assertIn("f.base = base;", out)

    def test_the_return_type_is_read_from_the_return(self) -> None:
        out = translate(
            "int main(void){ auto f = [](double x){ return x * 2.0; };"
            " return (int)f(1.5); }",
            "t.cpp",
        )
        self.assertIn("double __py2bin_lambda_1__op_call", out)

    def test_a_reference_capture_is_the_address_and_is_followed(self) -> None:
        """Which is what a reference is, once it is written out."""

        out = translate(
            "class H{public:int n;\n H(){n=0;}\n void put(int v){n+=v;}};\n"
            "int main(void){ H h; auto f = [&h](int v){ h.put(v); };"
            " f(2); return h.n; }",
            "t.cpp",
        )
        self.assertIn("H * h;", out)       # the member holds the address
        self.assertIn("f.h = &h;", out)    # and is given it where it is made

    def test_capturing_everything_takes_what_the_body_uses(self) -> None:
        """`[&]` and `[=]` capture what C++ says they do: what is mentioned.

        Read from the body rather than guessed at - a name the enclosing
        scope does not declare is a global or a function and needs nothing.
        """

        out = translate(
            "int main(void){ int a = 2, total = 0;"
            " auto f = [&](int n){ total += a * n; }; f(3); return total; }",
            "t.cpp",
        )
        self.assertIn("f.total = &total;", out)
        self.assertIn("f.a = &a;", out)

    def test_a_member_named_like_a_lambda_head_is_not_one(self) -> None:
        """`operator[](int i) {` reads exactly like `[](int i) {`.

        Stopping at the first one meant a member in a supplied header hid
        every real lambda after it in the file.
        """

        out = with_headers(
            "#include <string>\n"
            "int main(void){ std::string s; s.assign(\"ab\");"
            " auto f = [](int x){ return x; }; return f(s.size()); }"
        )
        self.assertIn("__py2bin_lambda_1", out)


class OverloadedTemplates(unittest.TestCase):
    def test_two_templates_of_one_name_both_survive(self) -> None:
        """`sort(first, last)` and `sort(first, last, less_than)`.

        Keyed by the name alone, the second replaced the first and every call
        to the two-argument form became unreadable.
        """

        out = with_headers(
            "#include <algorithm>\n"
            "int main(void){ int a[3]; a[0]=2; a[1]=1; a[2]=3;\n"
            "  std::sort(a, a + 3);\n"
            "  auto down = [](int x, int y){ return x > y; };\n"
            "  std::sort(a, a + 3, down);\n"
            "  return a[0]; }"
        )
        self.assertIn("void sort__int(", out)
        self.assertIn("void sort__int_py2bin_lambda_1(", out)


class Corpus(unittest.TestCase):
    """The corpus is the thing that catches what the unit tests do not.

    Every construct here got in because something broke on it, and a corpus
    that quietly shrinks stops being that. These do not run the programs -
    `tools/cpp_sweep.sh` does, against clang++ and across every target - they
    check that what it runs is still there.
    """

    def _corpus(self) -> "list[Path]":
        root = Path(__file__).resolve().parents[1] / "tools" / "cpp_corpus"
        return sorted(root.glob("*.cpp"))

    def test_every_program_still_translates(self) -> None:
        """Not what they mean - the sweep asks that - but that none is broken.

        A corpus program that stops translating is a regression whether or
        not anyone runs the sweep that day, and this runs on every change.
        """

        # Through the entry the build itself uses, which declares the
        # compiler's built-ins a program calls with nothing included:
        # `__builtin_popcount(x)` printed through a stream is a call whose
        # answer has to be known to choose the `<<`.
        for source in self._corpus():
            with self.subTest(program=source.stem):
                translate_unity((source,), (), "darwin-arm64")

    def test_the_corpus_covers_the_ground_it_is_meant_to(self) -> None:
        names = {source.stem for source in self._corpus()}
        for wanted in (
            "virtual_basic", "template_class", "references", "heap_new",
            "exception_basic", "lambda_captures", "std_vector", "std_string",
            "iostream_hello", "algorithm_sort", "filesystem_paths",
            "enum_plain", "static_member", "range_for", "init_list",
            "nested_class", "default_args", "casts", "operators_all",
        ):
            self.assertIn(wanted, names, f"{wanted} has gone from the corpus")
        self.assertGreater(len(names), 100)

    def test_a_supplied_header_has_its_own_includes_read(self) -> None:
        """Somebody's own `fstream` may include `<string>`, and often does.

        A header spelled without an extension is a C++ one, and reading C++ is
        what this stage is for - so it is pasted here and its own includes are
        resolved here too. Left for the preprocessor below, the `<string>`
        inside it reached a C compiler that ships no such header, and the
        classes the header declared were never translated at all.
        """

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "headers").mkdir()
            (root / "headers" / "fstream").write_text(
                "#include <string>\n"
                "namespace std { class ofstream {\n"
                "public: int written; ofstream() : written(0) {}\n"
                "void open(const std::string &name)"
                " { written = (int)name.size(); } }; }\n"
            )
            source = root / "main.cpp"
            source.write_text(
                "#include <fstream>\n#include <string>\n"
                "int main() { std::ofstream f;"
                " f.open(std::string(\"ab\")); return f.written; }\n"
            )
            written = translate(
                inline_local_includes(
                    source, (str(root / "headers"),), set(), set()
                ),
                str(source),
            )
        self.assertNotIn("#include <string>", written)
        self.assertIn("ofstream", written)

    def test_the_sweep_is_where_the_readme_says(self) -> None:
        root = Path(__file__).resolve().parents[1] / "tools"
        for name in ("cpp_sweep.sh", "cpp_differential.sh"):
            self.assertTrue((root / name).exists(), f"{name} is missing")


class MoreOfTheLanguage(unittest.TestCase):
    """What the sweep found once it stopped waiting to be told."""

    def test_a_multi_declarator_statement_declares_all_of_them(self) -> None:
        """`int a = 1, b = 2;` puts the type in front of the first only.

        A pattern looking for one type and one name never sees the rest, so
        `b` had no type at all - which is what stopped `[&]` from finding
        what to capture.
        """

        from py2bin.cpp_frontend import _declared_here

        found = _declared_here("int a = 1, b = 2; double *p = 0; char buf[8];")
        self.assertEqual(found.get("a"), "int")
        self.assertEqual(found.get("b"), "int")
        self.assertEqual(found.get("p"), "double *")
        self.assertEqual(found.get("buf"), "char *")

    def test_a_static_member_function_takes_no_object(self) -> None:
        out = translate(
            "class M{public: static int twice(int n){return n*2;} int k; M(){k=1;}};\n"
            "int main(void){ return M::twice(21); }",
            "t.cpp",
        )
        self.assertIn("M__twice(int n)", out)
        self.assertNotIn("M__twice(struct M", out)
        self.assertIn("M__twice(21)", out)

    def test_a_function_pointer_member_keeps_c_s_spelling(self) -> None:
        """`int (*op)(int)` puts the name inside the parentheses.

        Which is also why it was mistaken for a method declared here and
        defined elsewhere - both have parentheses, and only where the name
        sits tells them apart.
        """

        out = translate(
            "class H{public: int (*op)(int); H(){op=0;} int use(int n){return op(n);}};\n"
            "int main(void){ H h; return 0; }",
            "t.cpp",
        )
        self.assertIn("(*op)(int);", out)
        self.assertIn("this->op(n)", out)

    def test_a_free_function_may_return_a_class(self) -> None:
        """The same hidden pointer a method gets, for the same reason."""

        out = translate(
            "class R{public:int a;R(){a=0;}};\n"
            "R make(int x){ R r; r.a = x; return r; }\n"
            "int main(void){ R r = make(4); return r.a; }",
            "t.cpp",
        )
        self.assertIn("void make(struct R *__ret,", out)
        self.assertIn("make(&r, 4)", out)

    def test_a_derived_object_upcasts_at_a_reference_parameter(self) -> None:
        out = translate(
            "class S{public: virtual int id(){return 1;} virtual ~S(){}};\n"
            "class T : public S{public: int id(){return 2;}};\n"
            "int ask(S &s){ return s.id(); }\n"
            # Assigned rather than returned: returning an object that has a
            # destructor is refused, and says so.
            "int main(void){ T t; int n = ask(t); return n; }",
            "t.cpp",
        )
        self.assertIn("ask((struct S *)&t)", out)

    def test_a_class_pointer_member_is_already_the_address(self) -> None:
        """Taking one gave `&this->p`, which is a `T **`."""

        out = translate(
            "class A{public:int n;A(){n=1;} int get(){return n;}};\n"
            "class B{public: A *inner; B(){inner=0;} int use(){ return inner->get(); }};\n"
            "int main(void){ B b; return 0; }",
            "t.cpp",
        )
        self.assertIn("A__get(this->inner)", out)


class WhatTheHuntFound(unittest.TestCase):
    """Bugs found by probing, not by being told.

    Every one of these was reachable from ordinary C++ and none was in the
    corpus, which is the point: a corpus catches what it already knows.
    """

    def test_a_class_holding_another_constructs_it(self) -> None:
        """C++ writes the default constructor a class did not.

        Subobject construction was only put into a constructor the author
        wrote, so `class Outer { Inner in; };` left `in` as whatever was on
        the stack - a program that runs and is wrong, which is worse than one
        that is refused.
        """

        out = translate(
            "class Inner{public:int v;Inner(){v=5;}};\n"
            "class Outer{public: Inner in;};\n"
            "int main(){ Outer o; return o.in.v; }",
            "t.cpp",
        )
        self.assertIn("Inner__ctor(&this->in);", out)
        self.assertIn("Outer__ctor(&o);", out)

    def test_a_copy_runs_the_copy_constructor(self) -> None:
        """A bitwise copy of an object that owns something makes two owners."""

        source = (
            "class H{public:int n;H(int v){n=v;}H(const H &o){n=o.n+100;}};\n"
            "int use(H h){ return h.n; }\n"
            "int main(){ H a(3); return use(a); }"
        )
        out = translate(source, "t.cpp")
        self.assertIn("(&h, __by_value_h);", out)   # the copy constructor

    def test_two_members_in_one_declaration_are_both_members(self) -> None:
        """`int x, y;` - the type is in front of the first only.

        The struct was laid out correctly; the names simply were not in the
        set that drives implicit `this`, so a class could not reach its own
        `x` from its own methods.
        """

        out = translate(
            "struct P{ int x, y; void set(){ x = 1; y = 2; } };\n"
            "int main(){ P p; p.set(); return p.x; }",
            "t.cpp",
        )
        self.assertIn("this->x = 1", out)
        self.assertIn("this->y = 2", out)

    def test_an_array_of_pointers_is_still_one_inside_a_block(self) -> None:
        """The identical statement translated without the braces."""

        out = translate(
            "class I{public:int n;I(){n=5;}int get(){return n;}};\n"
            "int main(){ I a; I *all[1]; all[0]=&a;\n"
            "  for (int i=0;i<1;i++) { return all[i]->get(); } return 0; }",
            "t.cpp",
        )
        self.assertIn("I__get(all[i])", out)

    def test_a_default_argument_on_a_member_reaches_the_call(self) -> None:
        out = translate(
            "class C{public:int n;C(){n=0;}void bump(int by = 1){n+=by;}};\n"
            "int main(){ C c; c.bump(); c.bump(5); return c.n; }",
            "t.cpp",
        )
        self.assertIn("C__bump(&c, 1)", out)
        self.assertIn("C__bump(&c, 5)", out)

    def test_an_out_of_line_const_method_is_translated(self) -> None:
        """`const` after the parameters had no slot in the pattern, so the
        definition stayed as C++ while the call site was rewritten."""

        out = translate(
            "class B{public:B(int w){w_=w;} int width() const; private: int w_;};\n"
            "int B::width() const { return w_; }\n"
            "int main(){ B b(7); return b.width(); }",
            "t.cpp",
        )
        self.assertIn("B__width(struct B *this)", out)
        self.assertNotIn("B::width", out)

    def test_a_derived_pointer_upcasts_where_a_base_is_wanted(self) -> None:
        out = translate(
            "class S{public: virtual int id(){return 1;} virtual ~S(){}};\n"
            "class T : public S{public: int id(){return 2;}};\n"
            "int ask(S *s){ return s->id(); }\n"
            "S *pick(T *t){ return t; }\n"
            # Assigned rather than returned: returning an object with a
            # destructor is refused, and says so.
            "int main(){ T t; int n = ask(&t); return n; }",
            "t.cpp",
        )
        self.assertIn("return (struct S *)t;", out)
        self.assertIn("ask((struct S *)&t)", out)

    def test_copy_initialising_from_another_object(self) -> None:
        out = translate(
            "class B{public:int n;B(int v){n=v;}};\n"
            "int main(){ B a(3); B b = a; return b.n; }",
            "t.cpp",
        )
        self.assertIn("struct B b;", out)
        self.assertNotIn("struct B b = a", out)

    def test_a_temporary_becomes_an_object_with_a_name(self) -> None:
        """C has no expression that constructs anything."""

        out = translate(
            "class V{public:int n;V(int x){n=x;}};\n"
            "int take(V v){ return v.n; }\n"
            "int main(){ V t = V(5); return take(V(6)) + t.n; }",
            "t.cpp",
        )
        # The declaration's own object is the temporary; the argument needs
        # one of its own.
        self.assertIn("V__ctor(&t, 5)", out)
        self.assertIn("__py2bin_temp_", out)


class CapturingThis(unittest.TestCase):
    """`[this]` is how a callback inside a class is written.

    It was refused on the grounds that the enclosing class's type was not
    known - the lambda is written out before any class is read. The name was
    all that was missing, and the text has it.
    """

    def test_the_object_becomes_a_member_of_the_closure(self) -> None:
        out = translate(
            "class V{public:int n;\n V(){n=0;}\n void bump(){n=n+1;}\n"
            " int go(){ auto f = [this](){ bump(); }; f(); return n; }};\n"
            "int main(){ V v; return v.go(); }",
            "t.cpp",
        )
        self.assertIn("__py2bin_self", out)
        # Given the object where the closure is made...
        self.assertIn("__py2bin_self = this;", out)
        # ...and the body reaches the class through it.
        self.assertIn("V__bump(", out)

    def test_a_bare_member_name_goes_through_it_too(self) -> None:
        """Which is the whole of what capturing `this` buys."""

        out = translate(
            "class V{public:int n;\n V(){n=0;}\n"
            " int go(){ auto f = [this](){ n = n + 1; }; f(); return n; }};\n"
            "int main(){ V v; return v.go(); }",
            "t.cpp",
        )
        self.assertIn("__py2bin_self->n", out)

    def test_capture_defaults_take_the_object_as_well(self) -> None:
        """`[=]` and `[&]` inside a member function capture `this` in C++.

        Without it the body named a method that exists on no class the
        closure knows about.
        """

        for spelled in ("=", "&"):
            with self.subTest(capture=spelled):
                out = translate(
                    "class V{public:int n;\n V(){n=0;}\n void bump(){n=n+1;}\n"
                    f" int go(){{ auto f = [{spelled}](){{ bump(); }}; f();"
                    " return n; }};\n"
                    "int main(){ V v; return v.go(); }",
                    "t.cpp",
                )
                self.assertIn("__py2bin_self = this;", out)

    def test_a_capture_default_that_needs_nothing_takes_nothing(self) -> None:
        # A closure that never reaches the object should not hold one.
        out = translate(
            "class V{public:int n;\n V(){n=0;}\n"
            " int go(){ int k = 2; auto f = [=](int x){ return x * k; };"
            " return f(3); }};\n"
            "int main(){ V v; return v.go(); }",
            "t.cpp",
        )
        self.assertNotIn("__py2bin_self", out)

    def test_capturing_this_outside_a_class_says_so(self) -> None:
        with self.assertRaises(CppTranslationError) as caught:
            translate(
                "int main(){ auto f = [this](){ return 1; }; return f(); }",
                "t.cpp",
            )
        self.assertIn("outside any class", str(caught.exception))


class SecondHuntPass(unittest.TestCase):
    """Seven more of what probing found."""

    def test_delete_is_a_word_and_not_a_prefix(self) -> None:
        """`deleteAll()` became a call to `free`.

        The word boundary is the whole fix, and the failure it caused was an
        ordinary method silently turning into a deallocation.
        """

        out = translate(
            "class W{public:int deleted;int deleteLater;\n W(){deleted=0;deleteLater=3;}\n"
            " int deleteAll(){ deleted=1; return deleteLater; }};\n"
            "int main(){ W w; return w.deleteAll(); }",
            "t.cpp",
        )
        self.assertIn("W__deleteAll", out)
        self.assertNotIn("free(", out)

    def test_friend_asks_for_what_is_already_given(self) -> None:
        out = translate(
            "class P;\nclass O{ friend class P; public: int secret; O(){secret=42;} };\n"
            "class P{public: int read(O &o){ return o.secret; }};\n"
            "int main(){ O o; P p; return p.read(o); }",
            "t.cpp",
        )
        self.assertNotIn("friend", out)

    def test_the_address_of_a_reference_is_the_object(self) -> None:
        """`this == &other` in an assignment operator.

        A reference is a pointer here, so taking its address gave a `T **`.
        """

        out = translate(
            "class C{public:int n;C(){n=1;}\n"
            " C &operator=(const C &o){ if (this == &o) return *this; n=o.n; return *this; }};\n"
            "int main(){ C a; C b; a.n=7; b=a; return b.n; }",
            "t.cpp",
        )
        self.assertIn("this == o", out)

    def test_a_base_named_in_the_initialiser_list_is_constructed_with_it(
        self,
    ) -> None:
        """And *before* the derived class installs its own table.

        C++ builds an object base-first and its type changes as it goes;
        installing the table first let the base's constructor set it back, so
        every virtual call answered as the base.
        """

        out = translate(
            "class B{public:int n;B(int v){n=v;}virtual int show(){return n;}virtual ~B(){}};\n"
            "class S : public B{public:S(int v) : B(v*2) {} int show(){return B__NONE;}};\n".replace(
                "B__NONE", "B::show() + 1"
            )
            # Assigned first: returning an object with a destructor is refused.
            + "int main(){ S s(5); int n = s.show(); return n; }",
            "t.cpp",
        )
        body = out[out.index("S__ctor"):]
        first = body[: body.index("}")]
        self.assertLess(
            first.index("B__ctor"), first.index("__vptr"),
            "the table was installed before the base was constructed",
        )

    def test_a_base_implementation_can_be_named(self) -> None:
        """`Base::show()` is the one call a virtual does *not* dispatch."""

        out = translate(
            "class B{public:int n;B(){n=1;}virtual int show(){return n;}virtual ~B(){}};\n"
            "class S : public B{public: int show(){ return B::show() + 1; }};\n"
            "int main(){ S s; int n = s.show(); return n; }",
            "t.cpp",
        )
        self.assertIn("B__show(&this->__base)", out)

    def test_an_enum_declared_in_a_class_becomes_a_type_of_its_own(self) -> None:
        out = translate(
            "class M{public: enum Mode { Off, On }; Mode m; M(){m=On;}\n"
            " int get(){return (int)m;}};\n"
            "int main(){ M x; return x.get() + (int)M::Off; }",
            "t.cpp",
        )
        self.assertIn("enum Mode { Off, On };", out)
        # And above the struct that holds one, since C reads top to bottom.
        self.assertLess(out.index("enum Mode"), out.index("struct M {"))

    def test_a_static_const_given_its_value_in_the_class(self) -> None:
        out = translate(
            "class L{public: static const int limit = 10; int n; L(){n=0;}\n"
            " int room(){ return limit - n; }};\n"
            "int main(){ L l; return l.room() + L::limit; }",
            "t.cpp",
        )
        self.assertIn("L__limit = 10;", out)

    def test_a_grandparent_virtual_through_the_middle_class(self) -> None:
        """The table is read from the object, not from a base subobject.

        Applying the base adjustment to the receiver *and* to the path that
        finds the table counted it twice, and `A` has no `__base`.
        """

        out = translate(
            "class A{public: virtual int id(){return 1;} virtual ~A(){}};\n"
            "class B : public A{public:};\n"
            "class C : public B{public: int id(){return 3;}};\n"
            "int main(){ C c; B *p = (B *)&c; return p->id(); }",
            "t.cpp",
        )
        self.assertNotIn("__base.__base.__vptr", out.split("int main")[1])


class OutOfLineAndLiterals(unittest.TestCase):
    """What a file that embeds a web page runs into."""

    def test_a_lambda_in_an_out_of_line_method_finds_its_class(self) -> None:
        """`int Bridge::run() { ... }` has no class braces around it.

        The name says which class, which is the only thing the capture
        needed - and a method defined outside its class is where a callback
        is usually written.
        """

        out = translate(
            "class B{public:int n;B();void note();int run();};\n"
            "B::B(){n=0;}\n"
            "void B::note(){n=n+1;}\n"
            "int B::run(){ auto f = [this](){ note(); }; f(); return n; }\n"
            "int main(){ B b; return b.run(); }",
            "t.cpp",
        )
        self.assertIn("__py2bin_self = this;", out)
        self.assertIn("B__note(", out)

    def test_a_brace_inside_a_literal_is_not_a_brace(self) -> None:
        """A file embedding HTML or JavaScript is full of them.

        Counting braces inside strings puts every class body's end in the
        wrong place, and the text looks perfectly fine afterwards.
        """

        from py2bin.cpp_frontend import _matching

        text = 'class V { const char *p() { return "a{b"; } int n; };'
        # Without literal handling the stray `{` makes this run off the end.
        self.assertEqual(text[_matching(text, text.index("{")) - 1], "}")

    def test_a_class_holding_a_braced_literal_still_translates(self) -> None:
        out = translate(
            'class V{public:int n;V(){n=0;}\n'
            ' const char *page(){ return "<b style=\\"a{b}\\">{}</b>"; }\n'
            ' int go(){ auto f = [this](){ n = n + 1; }; f(); return n; }};\n'
            "int main(){ V v; return v.go(); }",
            "t.cpp",
        )
        self.assertIn("__py2bin_self", out)


class WrlCallbacks(unittest.TestCase):
    """`Microsoft::WRL::Callback<I>(lambda)` written out as the class it is.

    This is how every WebView2 program hands a completion handler to the
    loader, and the loader calls straight into the table the object carries.
    Nothing in the corpus reaches it - a COM interface needs a platform header
    - so it is checked here instead, and a shape that used to be refused is
    checked alongside the one that was not.
    """

    interfaces = """
    struct IUnknown {
        virtual HRESULT QueryInterface(REFIID, void **) = 0;
        virtual unsigned long AddRef() = 0;
        virtual unsigned long Release() = 0;
    };
    struct IDone : public IUnknown {
        virtual HRESULT Invoke(HRESULT, int) = 0;
    };
    """

    def translated(self, body: str) -> str:
        return translate(
            "typedef int HRESULT; typedef int REFIID;\n"
            "#define S_OK 0\n"
            "#define E_POINTER 1\n"
            + self.interfaces
            + body
        )

    def test_a_callback_that_carries_the_enclosing_object(self):
        out = self.translated(
            "struct Host {\n"
            "    int seen;\n"
            "    IDone *make() {\n"
            "        return Microsoft::WRL::Callback<IDone>(\n"
            "            [this](HRESULT code, int value) -> HRESULT {\n"
            "                seen = value; return code;\n"
            "            }).Get();\n"
            "    }\n"
            "};\n"
        )
        # The object holds the host it was written in, and reaches its member
        # through it rather than through a `this` that is now somebody else.
        self.assertIn("Host * __py2bin_self", out.replace("  ", " "))
        self.assertRegex(out, r"__py2bin_callback_\d+__vtable\[4\]")

    def test_a_callback_that_carries_nothing(self):
        # `[]` is ordinary C++ and used to be refused: py2bin always wrote a
        # member for the enclosing object, so a lambda with nothing to carry
        # had nowhere to be written and no class to be written in.
        out = self.translated(
            "IDone *make() {\n"
            "    return Microsoft::WRL::Callback<IDone>(\n"
            "        [](HRESULT code, int value) -> HRESULT {\n"
            "            return value == 0 ? code : S_OK;\n"
            "        }).Get();\n"
            "}\n"
        )
        self.assertRegex(out, r"__py2bin_callback_\d+__vtable\[4\]")
        self.assertNotIn("__py2bin_self", out)
        # And its constructor asks for nothing, because there is nothing to
        # hand it.
        self.assertRegex(out, r"__py2bin_callback_\d+__ctor\(struct \w+ \*this\)")

    def test_the_table_is_in_the_order_the_abi_says(self):
        # QueryInterface, AddRef, Release, then the interface's own method.
        # The order is the ABI: the loader reads slot 3 to invoke.
        out = self.translated(
            "IDone *make() {\n"
            "    return Microsoft::WRL::Callback<IDone>(\n"
            "        [](HRESULT code, int value) -> HRESULT { return code; }\n"
            "    ).Get();\n"
            "}\n"
        )
        table = re.search(r"__py2bin_callback_\d+__vtable\[4\] = \{([^}]*)\}", out)
        self.assertIsNotNone(table)
        slots = [one.strip() for one in table.group(1).split(",")]
        for wanted, slot in zip(
            ("QueryInterface", "AddRef", "Release", "Invoke"), slots
        ):
            self.assertTrue(slot.endswith(f"__{wanted}"), f"{slot} is not {wanted}")

    def test_a_capture_it_cannot_write_is_still_refused(self):
        with self.assertRaises(CppTranslationError) as raised:
            self.translated(
                "IDone *make(int held) {\n"
                "    return Microsoft::WRL::Callback<IDone>(\n"
                "        [held](HRESULT code, int value) -> HRESULT { return held; }\n"
                "    ).Get();\n"
                "}\n"
            )
        self.assertIn("captures held", str(raised.exception))


class ConditionsKeepTheirParentheses(unittest.TestCase):
    """`if (p) { p->method(); }` - checked, then called through.

    Parentheses around a bare name say nothing about the expression, so the
    pass that rewrites operators takes them off. It has a lookbehind to keep
    a call's argument list out of that, and the lookbehind reads one
    character: `f(p)` has a name against the `(` and is left alone, but
    `if (p)` has a space, so the `if`'s own parentheses were taken off too
    and the C came out as `if p { ... }`.

    Nothing about it is exotic - it is the commonest thing anyone writes with
    a pointer - and it made py2bin's own <wrl.h> unusable, since every ComPtr
    method guards on the pointer before calling through it.
    """

    program = (
        "struct Counted {\n"
        "    unsigned long refs;\n"
        "    Counted() { refs = 1; }\n"
        "    virtual unsigned long AddRef() { refs = refs + 1; return refs; }\n"
        "};\n"
    )

    def test_an_if_around_a_pointer_keeps_its_parentheses(self):
        out = translate(
            self.program
            + "int main() {\n"
            "    Counted thing;\n"
            "    Counted *p = &thing;\n"
            "    if (p) { p->AddRef(); }\n"
            "    return 0;\n"
            "}\n"
        )
        self.assertIn("if (p)", out)
        self.assertNotRegex(out, r"\bif\s+p\b")

    def test_a_while_around_a_pointer_keeps_its_parentheses(self):
        out = translate(
            self.program
            + "int main() {\n"
            "    Counted thing;\n"
            "    Counted *p = &thing;\n"
            "    while (p) { p->AddRef(); p = 0; }\n"
            "    return 0;\n"
            "}\n"
        )
        self.assertIn("while (p)", out)
        self.assertNotRegex(out, r"\bwhile\s+p\b")

    def test_parentheses_that_say_nothing_still_come_off(self):
        # The reason the pass exists: an inner operator has become a
        # temporary and the parentheses the program wrote are still around
        # its name, where a bare name is what the next pass matches. Asked of
        # the helper itself, because what reaches it is text a pass above
        # has already rewritten and no program spells it.
        from py2bin.cpp_frontend import _strip_parentheses_around

        self.assertEqual(
            _strip_parentheses_around("r = (v) * c;", "v"), "r = v * c;"
        )
        self.assertEqual(
            _strip_parentheses_around("return (v);", "v"), "return v;"
        )
        # And a call's argument list is still left alone, which is what the
        # lookbehind was there for.
        self.assertEqual(
            _strip_parentheses_around("__skip(v);", "v"), "__skip(v);"
        )

    def test_a_comptr_guarded_on_its_pointer_translates(self):
        # <wrl.h> itself, which is where this was found.
        out = with_headers(
            "#include <unknwn.h>\n"
            "#include <wrl.h>\n"
            "int main() {\n"
            "    Microsoft::WRL::ComPtr<IUnknown> held;\n"
            "    held.Reset();\n"
            "    return held.Get() == 0 ? 0 : 1;\n"
            "}\n"
        )
        self.assertNotRegex(out, r"\bif\s+this->ptr_\b")


_A_WINDOWS_INTERFACE = (
    "typedef long HRESULT;\n"
    "typedef struct EventRegistrationToken { long long value; }"
    " EventRegistrationToken;\n"
    "struct IThing {\n"
    "    virtual HRESULT STDMETHODCALLTYPE remove_Changed("
    "EventRegistrationToken token) = 0;\n"
    "    virtual HRESULT STDMETHODCALLTYPE get_Count(int *count) = 0;\n"
    "};\n"
)


class ACallThroughATableWindowsDeclared(unittest.TestCase):
    """A method a Windows interface declares is called as Windows calls it.

    `webView_->remove_WebMessageReceived(webMessageToken_)` hands an 8-byte
    struct to a method WebView2 implements, which reads it as its bytes in the
    register. The table's cast spelled the parameter as a pointer, the way
    this translator hands an object to a method of its own, and the token's
    address went where its value belonged - built, and silently wrong.
    """

    def test_the_cast_names_the_convention_and_takes_the_struct_by_value(self):
        out = translate(
            _A_WINDOWS_INTERFACE
            + "HRESULT forget(IThing *thing, EventRegistrationToken token) {\n"
            "    return thing->remove_Changed(token);\n"
            "}\n",
            "t.cpp",
        )
        self.assertIn(
            "((HRESULT (__stdcall *)(struct IThing *, struct "
            "EventRegistrationToken))((thing)->__vptr[0]))(thing, token)",
            out,
        )

    def test_a_class_of_the_programs_own_keeps_its_own_convention(self):
        out = translate(
            "typedef struct EventRegistrationToken { long long value; }"
            " EventRegistrationToken;\n"
            "struct Plain {\n"
            "    virtual int take(EventRegistrationToken token) {\n"
            "        return (int)token.value;\n"
            "    }\n"
            "};\n"
            "int plain(Plain *p, EventRegistrationToken token) {\n"
            "    return p->take(token);\n"
            "}\n",
            "t.cpp",
        )
        self.assertNotIn("__stdcall", out)
        self.assertIn(
            "((int (*)(struct Plain *, struct EventRegistrationToken *))"
            "((p)->__vptr[0]))(p, &token)",
            out,
        )

    def test_the_macro_a_hand_written_header_uses_names_it_too(self):
        # `STDMETHOD(name)` is `virtual HRESULT STDMETHODCALLTYPE name`, and a
        # name inside a macro's body was left for a pass that had already run.
        out = translate(
            "typedef long HRESULT;\n"
            "typedef struct EventRegistrationToken { long long value; }"
            " EventRegistrationToken;\n"
            "DECLARE_INTERFACE(IThing) {\n"
            "    STDMETHOD(remove_Changed)(EventRegistrationToken token) PURE;\n"
            "};\n"
            "HRESULT forget(IThing *thing, EventRegistrationToken token) {\n"
            "    return thing->remove_Changed(token);\n"
            "}\n",
            "t.cpp",
        )
        self.assertIn(
            "(HRESULT (__stdcall *)(struct IThing *, struct "
            "EventRegistrationToken))",
            out,
        )

    def test_an_override_of_one_is_declared_in_it_as_well(self):
        # Written without the word, and overriding a slot declared with it -
        # which is what makes it a method Windows may call.
        out = translate(
            "typedef long HRESULT;\n"
            "struct IHandler {\n"
            "    virtual HRESULT STDMETHODCALLTYPE Invoke(int *given) = 0;\n"
            "};\n"
            "struct Handler : IHandler {\n"
            "    HRESULT Invoke(int *given) override { *given = 7; return 0; }\n"
            "};\n"
            "int main() {\n"
            "    Handler h; IHandler *i = &h; int n = 0;\n"
            "    i->Invoke(&n);\n"
            "    return n;\n"
            "}\n",
            "t.cpp",
        )
        self.assertIn("HRESULT __stdcall Handler__Invoke(struct Handler *, int *);", out)
        self.assertRegex(out, r"static HRESULT __stdcall Handler__Invoke\(")

    def test_an_override_taking_an_object_by_value_is_refused_by_name(self):
        with self.assertRaisesRegex(
            CppTranslationError,
            "Handler::remove_Changed overrides a method a Windows interface "
            "declares",
        ):
            translate(
                _A_WINDOWS_INTERFACE
                + "struct Handler : IThing {\n"
                "    HRESULT remove_Changed(EventRegistrationToken token) override {\n"
                "        return 0;\n"
                "    }\n"
                "    HRESULT get_Count(int *count) override { *count = 1; return 0; }\n"
                "};\n"
                "int main() { Handler h; int n = 0; h.get_Count(&n); return n; }\n",
                "t.cpp",
            )

    def test_the_token_reaches_the_call_as_its_bytes_on_windows(self):
        import dataclasses

        from py2bin.c_frontend import compile_c_to_ir
        from py2bin.native.ir import HeapLoad, IndirectCall

        c = translate(
            _A_WINDOWS_INTERFACE
            + "HRESULT forget(IThing *thing, EventRegistrationToken token) {\n"
            "    return thing->remove_Changed(token);\n"
            "}\n"
            "int main() {\n"
            "    EventRegistrationToken k; k.value = 1;\n"
            "    IThing *t = 0;\n"
            "    return t ? (int)forget(t, k) : 0;\n"
            "}\n",
            "t.cpp",
        )

        def through(target: str) -> list:
            found: list = []

            def walk(node) -> None:
                if isinstance(node, IndirectCall):
                    found.append(node)
                if dataclasses.is_dataclass(node) and not isinstance(node, type):
                    for field in dataclasses.fields(node):
                        walk(getattr(node, field.name))
                elif isinstance(node, (list, tuple)):
                    for item in node:
                        walk(item)

            module = compile_c_to_ir(c, "t.c", target, cplusplus=True)
            for function in module.functions:
                walk(function.operations)
            walk(module.operations)
            return found

        (windows,) = through("windows-x86_64")
        self.assertIsInstance(windows.arguments[1], HeapLoad)
        self.assertEqual(windows.arguments[1].size, 8)
        # Off Windows the word means nothing, and the call is py2bin's own.
        (darwin,) = through("darwin-arm64")
        self.assertNotIsInstance(darwin.arguments[1], HeapLoad)


class AnIncludeGuardHoldingCode(unittest.TestCase):
    """An include guard holding code as well is written twice.

    Its directives go above the classes, as every directive does, and its code
    stays where it was written. Kept whole because a typedef in it counted as
    code, a guard kept its `#include` below the classes too - and `time_t
    Clock__stamp(...)` was written above the <time.h> that declares time_t.
    """

    def _translated_and_run(
        self, files: "dict[str, str]"
    ) -> "tuple[str, str | None]":
        import platform
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, text in files.items():
                (root / name).write_text(text, encoding="utf-8")
            entry = root / "main.cpp"
            out = translate_unity((entry,), (), "darwin-arm64")
            artifact = root / "program"
            compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
            printed = None
            if sys.platform == "darwin" and platform.machine() == "arm64":
                printed = subprocess.run(
                    [str(artifact)], capture_output=True, text=True
                ).stdout
        return out, printed

    def test_the_include_goes_above_the_class_that_needs_it(self) -> None:
        out, printed = self._translated_and_run(
            {
                "clock.h": (
                    "#ifndef CLOCK_H\n#define CLOCK_H\n#include <time.h>\n"
                    "typedef unsigned long count_t;\n"
                    "class Clock {\npublic:\n"
                    "    time_t stamp() { return (time_t)42; }\n"
                    "    count_t ticks() { return 7; }\n};\n#endif\n"
                ),
                "main.cpp": (
                    '#include <stdio.h>\n#include "clock.h"\n'
                    'int main() { Clock c; printf("%ld %lu\\n", '
                    "(long)c.stamp(), (unsigned long)c.ticks()); return 0; }\n"
                ),
            }
        )
        self.assertLess(out.index("#include <time.h>"), out.index("Clock__stamp"))
        if printed is not None:
            self.assertEqual(printed, "42 7\n")

    def test_a_guard_pasted_inside_another_is_written_twice_as_well(self) -> None:
        out, printed = self._translated_and_run(
            {
                "ticks.h": (
                    "#ifndef TICKS_H\n#define TICKS_H\n#include <time.h>\n"
                    "typedef unsigned long ticks_t;\n#endif\n"
                ),
                "clock.h": (
                    '#ifndef CLOCK_H\n#define CLOCK_H\n#include "ticks.h"\n'
                    "typedef int reading_t;\n"
                    "class Clock {\npublic:\n"
                    "    time_t stamp() { return (time_t)42; }\n"
                    "    ticks_t ticks() { return 7; }\n};\n#endif\n"
                ),
                "main.cpp": (
                    '#include <stdio.h>\n#include "clock.h"\n'
                    'int main() { Clock c; printf("%ld %lu\\n", '
                    "(long)c.stamp(), (unsigned long)c.ticks()); return 0; }\n"
                ),
            }
        )
        self.assertLess(out.index("#include <time.h>"), out.index("Clock__stamp"))
        if printed is not None:
            self.assertEqual(printed, "42 7\n")

    def test_a_com_header_keeps_hresult_beside_a_name_of_the_programs_own(self) -> None:
        # The shape examples/webview2 has: py2bin's <unknwn.h> and a typedef
        # of the program's own in one guard. HRESULT is declared by what that
        # header includes, and went below the class that answers one.
        out, printed = self._translated_and_run(
            {
                "local.h": (
                    "#ifndef LOCAL_H\n#define LOCAL_H\n#include <unknwn.h>\n"
                    "typedef int BOOL;\n#endif\n"
                ),
                "main.cpp": (
                    '#include <stdio.h>\n#include "local.h"\n'
                    "class Thing : public IUnknown {\npublic:\n"
                    "    HRESULT QueryInterface(REFIID riid, void **object) {\n"
                    "        *object = this; return S_OK;\n    }\n"
                    "    unsigned long AddRef() { return 2; }\n"
                    "    unsigned long Release() { return 1; }\n};\n"
                    "int main() { Thing t; BOOL yes = 1; IUnknown *u = &t;\n"
                    '    printf("%d %d\\n", (int)u->AddRef(), yes); return 0; }\n'
                ),
            }
        )
        self.assertLess(
            out.index("#include <wtypes.h>"), out.index("Thing__QueryInterface")
        )
        if printed is not None:
            self.assertEqual(printed, "2 1\n")

    def test_the_two_copies_of_a_guard(self) -> None:
        from py2bin.cpp_frontend import _hoisted_directives

        directives, kept = _hoisted_directives(
            [
                "#ifndef CLOCK_H",
                "#define CLOCK_H",
                "#pragma once",
                "#include <time.h>",
                "typedef long count_t;",
                "#endif",
            ]
        )
        # Without its `#define` above: a name defined before the header still
        # skips both copies, and one that was not is defined where it was.
        self.assertEqual(
            directives,
            ["#ifndef CLOCK_H", "#pragma once", "#include <time.h>", "#endif"],
        )
        self.assertEqual(
            kept,
            ["#ifndef CLOCK_H", "#define CLOCK_H", "typedef long count_t;", "#endif"],
        )

    def test_what_is_not_plainly_a_guard_stays_whole(self) -> None:
        from py2bin.cpp_frontend import _hoisted_directives

        shapes = {
            "a second arm": [
                "#ifndef MODE_H", "#define MODE_H", "#include <time.h>",
                "int mode(void);", "#else", "int other(void);", "#endif",
            ],
            "a pragma about the lines around it": [
                "#ifndef PACKED_H", "#define PACKED_H", "#include <time.h>",
                "#pragma pack(1)", "struct P { char a; int b; };", "#endif",
            ],
            "its own name read again": [
                "#ifndef NAME_H", "#define NAME_H", "#include <time.h>",
                "#undef NAME_H", "int value;", "#endif",
            ],
            "something else defined first": [
                "#ifndef FIRST_H", "#define OTHER 1", "#include <time.h>",
                "int value;", "#endif",
            ],
        }
        for label, lines in shapes.items():
            with self.subTest(label):
                directives, kept = _hoisted_directives(list(lines))
                self.assertEqual(directives, [])
                self.assertEqual(kept, lines)

    def test_a_directive_after_code_stays_after_it(self) -> None:
        # OpenSSL's <kdf.h> declares its functions and only then defines the
        # names that expand to numbers. Lifted above the declarations with
        # the rest, a directive written after code can change what that code
        # reads - so only the ones leading the code go up.
        from py2bin.cpp_frontend import _hoisted_directives

        directives, kept = _hoisted_directives(
            [
                "#ifndef KDF_H",
                "#define KDF_H",
                "#include <stddef.h>",
                "int kdf_mode(int wanted);",
                "#define KDF_MODE_EXPAND 2",
                "#endif",
            ]
        )
        self.assertEqual(
            directives, ["#ifndef KDF_H", "#include <stddef.h>", "#endif"]
        )
        self.assertEqual(
            kept,
            [
                "#ifndef KDF_H",
                "#define KDF_H",
                "int kdf_mode(int wanted);",
                "#define KDF_MODE_EXPAND 2",
                "#endif",
            ],
        )

    def test_a_continued_directive_moves_in_one_piece(self) -> None:
        # `# define ALIAS \` and the name on the next line are one directive.
        # Taken a line at a time the name stayed behind as a line of code, and
        # the lifted line continued onto whatever directive came next.
        from py2bin.cpp_frontend import _hoisted_directives

        directives, kept = _hoisted_directives(
            ["#define KDF_ALIAS \\", "            KDF_MODE_EXPAND", "int value;"]
        )
        self.assertEqual(
            directives, ["#define KDF_ALIAS \\", "            KDF_MODE_EXPAND"]
        )
        self.assertEqual(kept, ["int value;"])

    def test_a_header_shaped_like_openssls_kdf_builds(self) -> None:
        out, printed = self._translated_and_run(
            {
                "kdf.h": (
                    "#ifndef KDF_H\n# define KDF_H\n# include <time.h>\n"
                    "int kdf_mode(int wanted);\n"
                    "# define KDF_MODE_EXPAND 2\n"
                    "# define KDF_ALIAS_EXPAND \\\n"
                    "            KDF_MODE_EXPAND\n"
                    "class Kdf {\npublic:\n"
                    "    time_t made() { return (time_t)8; }\n};\n"
                    "#endif\n"
                ),
                "main.cpp": (
                    '#include <stdio.h>\n#include "kdf.h"\n'
                    "int kdf_mode(int wanted) { return wanted; }\n"
                    "int main() {\n    Kdf k;\n"
                    '    printf("%d %ld\\n", kdf_mode(KDF_ALIAS_EXPAND), '
                    "(long)k.made());\n    return 0;\n}\n"
                ),
            }
        )
        self.assertLess(out.index("# include <time.h>"), out.index("Kdf__made"))
        if printed is not None:
            self.assertEqual(printed, "2 8\n")


def _built_and_run(source: str, given: str = "") -> "str | None":
    """Build a C++ program for darwin-arm64, and run it where that is the host.

    `given` is what it reads on standard input - and nothing, by default,
    rather than whatever the test run's own input is.
    """

    import platform
    import subprocess
    import sys

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        entry = root / "program.cpp"
        entry.write_text(source, encoding="utf-8")
        artifact = root / "program"
        compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
        if sys.platform != "darwin" or platform.machine() != "arm64":
            return None
        return subprocess.run(
            [str(artifact)], input=given, capture_output=True, text=True, timeout=120
        ).stdout


_A_POINT = (
    "#include <cstdio>\n"
    "struct Point {\n"
    "    int x;\n"
    "    Point() : x(0) { printf(\"Point()\\n\"); }\n"
    "    Point(int x) : x(x) {}\n"
    "    int twice() const { return x * 2; }\n"
    "};\n"
)


class TextThatReadsLikeCode(unittest.TestCase):
    """A string literal is printed as it was written, whatever it holds.

    Nearly every pass that turns C++ into C read a string as readily as code,
    so a program's text came out as something else: `"p.twice()"` printed
    `Point__twice(&p)`, and `"Point(1)"` was a Point built for nothing whose
    name was printed instead.
    """

    def test_strings_keep_what_they_hold(self) -> None:
        shapes = [
            "p.twice()", "new Point(1)", "Point(1)", "class A { };",
            "namespace n { }", "template<typename T>", "delete p;",
            "static_cast<int>(x)", "[&](int a) { return a; }",
        ]
        listed = ", ".join(f'"{one}"' for one in shapes)
        out = translate(
            _A_POINT
            + "int main() {\n"
            + f"    const char *shapes[] = {{ {listed} }};\n"
            + "    Point p(3);\n"
            + "    for (const char *s : shapes) printf(\"%s\\n\", s);\n"
            + "    return p.twice();\n}\n",
            "t.cpp",
        )
        for one in shapes:
            self.assertIn(f'"{one}"', out)
        self.assertNotIn("__py2bin_lit_", out)

    def test_a_class_named_in_its_own_constructors_text_builds_nothing(self) -> None:
        # Read as a temporary, this was a constructor building another of its
        # own class every time it ran - and printing the temporary's name.
        out = translate(_A_POINT + "int main() { Point p; return p.x; }\n", "t.cpp")
        self.assertIn('printf("Point()\\n");', out)
        self.assertNotIn("__py2bin_temp", out)

    def test_a_character_that_is_punctuation_is_written_as_its_escape(self) -> None:
        out = translate(
            "#include <cstdio>\n"
            "struct S { char open() const { return '{'; } };\n"
            "int main() { S s; return s.open() == '{'; }\n",
            "t.cpp",
        )
        self.assertIn("'\\x7b'", out)

    def test_the_program_prints_its_text(self) -> None:
        printed = _built_and_run(
            _A_POINT
            + "int main() {\n"
            + "    Point p(3);\n"
            + "    printf(\"%s|%s|%s\\n\", \"Point(1) and Point()\", \"p.twice()\",\n"
            + "           \"namespace n { }\");\n"
            + "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "Point(1) and Point()|p.twice()|namespace n { }\n")


_COUNTED = (
    "#include <cstdio>\n"
    "#include <vector>\n"
    "struct C {\n"
    "    int v;\n"
    "    C() : v(0) {}\n"
    "    C(int v) : v(v) {}\n"
    "    C(const C &o) : v(o.v) { printf(\"copy %d\\n\", o.v); }\n"
    "    C &operator=(const C &o) { v = o.v; printf(\"assign %d\\n\", o.v); return *this; }\n"
    "};\n"
)


class CopiesThatCopy(unittest.TestCase):
    """An object is copied by its class's own code wherever C++ copies one.

    A class that wrote a copy constructor or an assignment, one with a table
    pointer, and one holding or deriving from either - which is every class
    holding a vector - is copied by calls, which the C stage makes for any
    copy of its struct however the translation came to write it. Copied as
    bytes, two objects shared what the first owned, and a `Base` copied from
    a `Derived` answered virtual calls as the `Derived`.
    """

    def test_the_c_stage_is_told_what_copies_each_class(self) -> None:
        out = with_headers(
            _COUNTED
            + "struct Holder { std::vector<int> items; };\n"
            + "int main() { C a(1); C b = a; Holder h; Holder g = h; return b.v; }\n"
        )
        self.assertRegex(out, r"#pragma py2bin owning C C__ctor__\w+ C__op_assign")
        # Holder wrote nothing, and is copied by the copy C++ writes for it.
        self.assertIn(
            "#pragma py2bin owning Holder Holder__py2bin_copy Holder__py2bin_assign",
            out,
        )
        self.assertIn("static void Holder__py2bin_copy(struct Holder *this", out)

    def test_a_struct_holding_a_vector_is_a_vector_of_its_own(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <vector>\n"
            "struct Bag { std::vector<int> items; int n; };\n"
            "int main() {\n"
            "    Bag b; b.items.push_back(1); b.n = 1;\n"
            "    Bag c = b; c.items[0] = 5; c.items.push_back(6);\n"
            "    Bag d; d = b; d.items[0] = 9;\n"
            "    printf(\"%d %d %d %d\\n\", b.items[0], (int)b.items.size(), c.items[0], d.items[0]);\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1 1 5 9\n")

    def test_a_returned_parameter_is_copied_into_the_answer(self) -> None:
        # Once into the parameter and once into the answer, both by the copy
        # constructor: the answer is a new object, not one assigned over.
        printed = _built_and_run(
            _COUNTED
            + "C pass(C p) { return p; }\n"
            + "int main() { C a(1); C r = pass(a); printf(\"%d\\n\", r.v); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "copy 1\ncopy 1\n1\n")

    def test_a_derived_class_is_copied_whole(self) -> None:
        printed = _built_and_run(
            _COUNTED
            + "struct D : C { int extra; };\n"
            + "int main() { D d; d.v = 5; d.extra = 6; D e = d;\n"
            + "    printf(\"%d %d\\n\", e.v, e.extra); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "copy 5\n5 6\n")

    def test_a_base_copied_from_a_derived_is_a_base(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Base { virtual const char *name() const { return \"base\"; } };\n"
            "struct Derived : Base { const char *name() const override { return \"derived\"; } };\n"
            "int main() {\n"
            "    Derived d; const Base &r = d;\n"
            "    Base sliced = r; Base assigned; assigned = r;\n"
            "    printf(\"%s %s %s\\n\", r.name(), sliced.name(), assigned.name());\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "derived base base\n")

    def test_a_member_built_from_a_reference_is_built_from_what_it_names(self) -> None:
        out = translate(
            _COUNTED
            + "struct W { C c; W(const C &x) : c(x) {} };\n"
            + "int main() { C a(1); W w(a); return w.c.v; }\n",
            "t.cpp",
        )
        # The reference is carried as the pointer to what it names, so that
        # pointer is the source - and `&x` was the address of the pointer.
        self.assertRegex(out, r"C__ctor__\w+\(&this->c, x\);")


class AVectorOwnsItsElements(unittest.TestCase):
    """A vector builds, copies and takes apart its elements as libc++ does.

    Each element is built where it stands, copied by its own copy, assigned
    where one is already there, and taken apart when it goes; growing builds
    the new element first and then moves the old ones. The order is libc++'s
    because that is the vector a program on this machine is compiled
    against, and a class that says something as it is copied says the same
    things here.
    """

    def test_the_order_libcxx_does_it_in(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <vector>\n"
            "struct C {\n    int v;\n"
            "    C() : v(0) { printf(\"default\\n\"); }\n"
            "    C(int v) : v(v) {}\n"
            "    C(const C &o) : v(o.v) { printf(\"copy %d\\n\", o.v); }\n"
            "    C &operator=(const C &o) { v = o.v; printf(\"assign %d\\n\", o.v); return *this; }\n"
            "    ~C() { printf(\"drop %d\\n\", v); }\n};\n"
            "int main() {\n"
            "    std::vector<C> v; C a(1), b(2);\n"
            "    v.push_back(a); v.push_back(b);\n"
            "    printf(\"-- insert\\n\"); v.insert(v.begin(), a);\n"
            "    printf(\"-- erase\\n\"); v.erase(v.begin());\n"
            "    printf(\"-- resize\\n\"); v.resize(3);\n"
            "    printf(\"-- %d %d\\n\", (int)v.size(), (int)v.capacity());\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            # What clang++ and libc++ print for the same program.
            self.assertEqual(
                printed,
                "copy 1\ncopy 2\ncopy 1\ndrop 1\n"
                "-- insert\ncopy 1\ncopy 1\ncopy 2\ndrop 1\ndrop 2\n"
                "-- erase\nassign 1\nassign 2\ndrop 2\n"
                "-- resize\ndefault\n-- 3 4\n"
                "drop 2\ndrop 1\ndrop 0\ndrop 2\ndrop 1\n",
            )

    def test_n_copies_of_a_number_is_not_a_range(self) -> None:
        # The range constructor is a template the standard constrains to
        # iterators, and copying it for `int` read `(3, 7)` as a range.
        printed = _built_and_run(
            "#include <cstdio>\n#include <vector>\n"
            "int main() { std::vector<int> r(3, 7); std::vector<std::vector<int>> g(2, r);\n"
            "    g[1][0] = 1; printf(\"%d %d %d %d\\n\", (int)r.size(), r[2], g[0][0], g[1][0]);\n"
            "    return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3 7 7 1\n")

    def test_a_pointer_assigned_is_not_an_object_assigned(self) -> None:
        # `items = fresh;` with `items` a `T *` of a class with an assignment
        # of its own: read as an object assignment, the old storage was
        # handed to `T::operator=` as though it were an element.
        out = translate(
            _COUNTED
            + "struct Keep { C *items; void put(C *fresh) { items = fresh; } };\n"
            + "int main() { Keep k; C c(1); k.put(&c); return k.items->v; }\n",
            "t.cpp",
        )
        self.assertIn("this->items = fresh;", out)

    def test_the_address_of_a_member_reached_through_a_reference(self) -> None:
        out = translate(
            "struct S { int items[4]; };\n"
            "int *second(S &s) { return &s.items[1]; }\n"
            "int main() { S s; s.items[1] = 3; return *second(s); }\n",
            "t.cpp",
        )
        self.assertIn("&s->items[1]", out)


class AnArrayOfStringsWalked(unittest.TestCase):
    """`for (const char *s : names)` over an array, however it is spelled."""

    def test_the_extent_is_read_with_the_star_against_the_name(self) -> None:
        out = translate(
            "#include <cstdio>\n"
            "int main() { const char *names[] = { \"a\", \"b\", };\n"
            "    for (const char *s : names) printf(\"%s\", s); return 0; }\n",
            "t.cpp",
        )
        # Two, not three: the trailing comma ends the list.
        self.assertRegex(out, r"__py2bin_each_\d+ < 2;")
        self.assertNotIn("names.size()", out)


class StringsThatGrow(unittest.TestCase):
    """A string owns its characters and holds as many as it is given.

    It was `char buf[256]`, and every operation stopped at the 255th
    character without a word - a program building JSON or reading a file was
    handed its output cut short.
    """

    def test_no_fixed_buffer_is_left(self) -> None:
        from py2bin.cpp_frontend import _BUILTIN_CPP_HEADERS

        header = _BUILTIN_CPP_HEADERS["string"]
        self.assertNotRegex(header, r"\[\s*256\s*\]")
        self.assertIn("char *__data;", header)

    def test_a_long_string_keeps_every_character(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "int main() {\n"
            "    std::string s; for (int i = 0; i < 1000; i++) s += (char)('a' + i % 26);\n"
            "    std::wstring w(600, L'x');\n"
            "    std::string u = s + std::string(600, 'y');\n"
            "    printf(\"%zu %zu %zu %c %c\\n\", s.size(), w.size(), u.size(), s[999], u[1599]);\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1000 600 1600 l y\n")

    def test_a_copy_is_a_string_of_its_own(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "std::string shout(std::string s) { s += \"!\"; return s; }\n"
            "int main() {\n"
            "    std::string a = \"hello\"; std::string b = a; b[0] = 'J';\n"
            "    std::string c; c = a; c += \" world\";\n"
            "    printf(\"%s|%s|%s|%s\\n\", a.c_str(), b.c_str(), c.c_str(), shout(a).c_str());\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "hello|Jello|hello world|hello!\n")

    def test_what_find_and_compare_answer(self) -> None:
        # npos is the largest size_t, and compare answers the difference of
        # the first bytes that differ, read unsigned - libc++'s answers.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "int main() {\n"
            "    std::string s = \"abc\";\n"
            "    printf(\"%zu %d %d %d %zu\\n\", s.find('z'), s.compare(\"abz\"),\n"
            "           s.compare(\"ab\"), std::string(\"\\xff\").compare(\"a\"), s.capacity());\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "18446744073709551615 -23 1 158 22\n")

    def test_an_answer_made_from_something_else(self) -> None:
        # `return "fallback";` in a function answering a string builds the
        # string from the characters; copied as though it were one, the C
        # stage was handed the address of a literal.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "std::string fallback() { return \"fallback\"; }\n"
            "int main() { printf(\"%s\\n\", fallback().c_str()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "fallback\n")


class ExceptionsFromConstructorsAndArguments(unittest.TestCase):
    """What a constructor that threw did not build is not taken apart, and an
    argument that throws is worked out before the call it is handed to."""

    def test_an_object_whose_constructor_threw_is_not_destroyed(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "static int live = 0;\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct R { int v; R(int x) : v(x) { if (x < 0) throw E(x); ++live; } ~R() { --live; } };\n"
            "int take(const R &r) { return r.v; }\n"
            "int main() {\n"
            "    int got = 0;\n"
            "    try { R a(1); R b(-2); printf(\"not reached\\n\"); } catch (const E &e) { got += e.c; }\n"
            "    try { int t = take(R(-4)); printf(\"not reached %d\\n\", t); } catch (const E &e) { got += e.c; }\n"
            "    printf(\"%d %d\\n\", got, live);\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "-6 0\n")

    def test_the_marks_of_where_objects_begin_are_gone_from_the_c(self) -> None:
        out = translate(
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct R { int v; R(int x) : v(x) { if (x < 0) throw E(x); } ~R() {} };\n"
            "int main() { try { R b(-2); } catch (const E &e) { return e.c; } return 0; }\n",
            "t.cpp",
        )
        self.assertNotIn("__py2bin_built", out)

    def test_an_argument_that_throws_stops_the_call(self) -> None:
        # Both can throw, so both are lifted out of the statement - and the
        # one inside the other's arguments has to be lifted, and checked,
        # first. Lifted outermost first, g ran with f(-4) already thrown.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "static int calls = 0;\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "int f(int x) { calls++; if (x < 0) throw E(x); return x * 10; }\n"
            "int g(int a, int b) { calls++; if (a + b < 0) throw E(a + b); return a + b; }\n"
            "int main() {\n"
            "    int got = 0, r = 0;\n"
            "    try { r = g(f(1), f(2)); r += g(f(3), f(-4)); } catch (const E &e) { got = e.c; }\n"
            "    printf(\"%d %d %d\\n\", r, got, calls);\n"
            "    return 0;\n}\n"
        )
        if printed is not None:
            self.assertEqual(printed, "30 -4 5\n")


class ReferencesToPointers(unittest.TestCase):
    """`T *const &` given a pointer, an address or a new object.

    What `push_back(const T &)` becomes in a vector of pointers. The
    reference binds to the pointer where one is named, and to a temporary
    holding the value where it is an expression; neither was done, and the
    pointer itself went where its address was wanted.
    """

    def test_a_vector_of_pointers_is_pushed_to(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <vector>\n"
            "struct Shape { int n; };\n"
            "int main() { Shape s{3}; std::vector<Shape *> b; Shape *p = &s;\n"
            "    b.push_back(p); b.push_back(&s); b.push_back(new Shape());\n"
            "    printf(\"%d %d %d\\n\", (int)b.size(), b[1]->n, b[2]->n); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3 3 0\n")

    def test_a_method_taking_one_is_handed_each_kind(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Shape { int n; };\n"
            "struct Bag { Shape *items[4]; int count; Bag() : count(0) {}\n"
            "    void add(Shape *const &p) { items[count++] = p; } };\n"
            "int main() { Shape s{3}; Shape t{4}; Bag b; Shape *p = &s;\n"
            "    b.add(p); b.add(&t); b.add(new Shape());\n"
            "    printf(\"%d %d %d %d\\n\", b.count, b.items[0]->n, b.items[1]->n, b.items[2]->n); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3 3 4 0\n")

    def test_a_function_taking_one_is_handed_an_expression(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Shape { int n; };\n"
            "int take(Shape *const &p) { return p->n; }\n"
            "int main() { Shape s{7}; Shape *p = &s;\n"
            "    printf(\"%d %d\\n\", take(p), take(&s)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "7 7\n")


class CallsTypedWhereTheyStand(unittest.TestCase):
    """An overloaded member chosen by the declaration nearest above the call.

    `out.text.assign(buffer)` in <filesystem>, beside its own `char
    buffer[260]`, was typed by a `wchar_t buffer[8]` the program declared in
    another function, and no `assign` takes one.
    """

    def test_the_local_of_the_same_name_is_the_one_read(self) -> None:
        out = with_headers(
            "#include <string>\n"
            "struct Holder { std::string text; };\n"
            "static Holder narrow() { Holder out; char buffer[8] = \"ab\"; out.text.assign(buffer); return out; }\n"
            "int main() { wchar_t buffer[8] = L\"w\"; Holder h = narrow(); return (int)h.text.size() + (int)buffer[0]; }\n"
        )
        # `out` is the room the caller gave, once the answer is built where
        # it goes - reached through a pointer to it, then.
        self.assertRegex(
            out, r"string__assign__1__char_p\(&out(?:\.|->)text, buffer\)"
        )

    def test_a_reference_answered_past_a_destructor(self) -> None:
        # A function answering `int &` with an object to destroy on the way
        # out keeps where the answer is across the destructor - as a pointer:
        # kept as the reference, C was handed `int &answer = ...`.
        source = (
            "#include <cstdio>\n"
            "static int gone = 0;\n"
            "struct Guard { ~Guard() { gone++; } };\n"
            "struct Table { int cells[4]; int &at(int k) { Guard g; return cells[k]; } };\n"
            "int main() { Table t; t.cells[2] = 5; t.at(2) += 1;\n"
            "    printf(\"%d %d\\n\", t.cells[2], gone); return 0; }\n"
        )
        self.assertNotRegex(translate(source, "t.cpp"), r"int\s*&\s*__py2bin_answer")
        printed = _built_and_run(source)
        if printed is not None:
            self.assertEqual(printed, "6 1\n")


class ABitwiseNotIsNotADestructor(unittest.TestCase):
    """`~(unsigned long)15` in a method of a class with a destructor.

    The destructor is stored under the name `~`, and every reader of the
    members a call can reach builds a pattern of `name(` from them - so the
    complement of a cast was read as the class calling its own destructor,
    handed the cast as its argument.
    """

    def test_the_complement_of_a_cast(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "static int gone = 0;\n"
            "struct Room { unsigned long size; ~Room() { gone++; }\n"
            "    unsigned long rounded() const { return (size + 15) & ~(unsigned long)15; }\n"
            "    unsigned long low() const { return size & ~(unsigned long)(7); } };\n"
            "int main() { { Room r{37}; printf(\"%lu %lu\\n\", r.rounded(), r.low()); }\n"
            "    printf(\"%d\\n\", gone); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "48 32\n1\n")


class HandlersChosenByType(unittest.TestCase):
    """A handler takes what it is written for, and nothing else.

    A lone handler took whatever arrived - `catch (const A &)` inside a try
    for B ran A's handler and carried on - and every value that was not an
    object shared one kind, so `throw 'c'` was caught by `catch (int x)`.
    """

    def test_a_lone_handler_lets_another_type_past(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct A { int v; A(int x) : v(x) {} };\n"
            "struct B { int v; B(int x) : v(x) {} };\n"
            "int main() { int trace = 0;\n"
            "    try { try { throw B(4); } catch (const A &a) { trace += 1; } trace += 10; }\n"
            "    catch (const B &b) { trace += 100 * b.v; }\n"
            "    printf(\"%d\\n\", trace); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "400\n")

    def test_values_are_told_apart_by_their_type(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "enum class Err { None, Big };\n"
            "int main() { int got = 0; double half = 0;\n"
            "    try { throw 42; } catch (int x) { got = x; }\n"
            "    try { throw 'c'; } catch (int x) { got += 1000; } catch (char c) { got += c; }\n"
            "    try { throw 2.5; } catch (int x) { got += 7; } catch (double d) { half = d; }\n"
            "    try { throw \"oops\"; } catch (const char *m) { got += m[1]; }\n"
            "    try { throw Err::Big; } catch (Err e) { got += e == Err::Big ? 5 : 6; }\n"
            "    printf(\"%d %.2f\\n\", got, half); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "257 2.50\n")

    def test_a_handler_for_a_base_takes_what_derives_from_it(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Base { int k; Base(int v) : k(v) {} virtual ~Base() {} virtual int code() const { return k; } };\n"
            "struct Mid : Base { Mid(int v) : Base(v) {} int code() const override { return k * 10; } };\n"
            "struct Leaf : Mid { Leaf(int v) : Mid(v) {} };\n"
            "int f(int which) {\n"
            "    try { if (which == 0) throw Leaf(1); if (which == 1) throw Base(2); return 0; }\n"
            "    catch (const Mid &m) { return 100 + m.code(); }\n"
            "    catch (const Base &b) { return 200 + b.code(); }\n"
            "}\n"
            "int main() { printf(\"%d %d\\n\", f(0), f(1)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "110 202\n")

    def test_unnamed_and_by_value(self) -> None:
        # `catch (const E &)` names nothing, and `catch (E e)` copies what
        # is in flight with E's own copy - E has no default constructor,
        # which building one and assigning over it needed.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct F { int d; };\n"
            "int main() { int n = 0;\n"
            "    try { throw F{2}; } catch (const E &) { n = 1; } catch (const F &) { n = 2; }\n"
            "    try { throw E(5); } catch (E e) { e.c += 1; n += e.c * 10; }\n"
            "    printf(\"%d\\n\", n); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "62\n")


class ThrowsWrittenWithBraces(unittest.TestCase):
    def test_an_aggregate_and_a_class_thrown_from_braces(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "struct ParseError { std::string message; int line; };\n"
            "struct Code { int c; Code(int v) : c(v * 2) {} };\n"
            "void parse(int line) { if (line == 3) throw ParseError{\"unexpected token at \" + std::to_string(line), line}; }\n"
            "int main() {\n"
            "    try { for (int i = 1; i < 5; i++) parse(i); } catch (const ParseError &e) { printf(\"%s (%d)\\n\", e.message.c_str(), e.line); }\n"
            "    try { throw Code{21}; } catch (const Code &k) { printf(\"%d\\n\", k.c); }\n"
            "    return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "unexpected token at 3 (3)\n42\n")


class TheStandardExceptions(unittest.TestCase):
    """<stdexcept> as libc++ has it: two families under std::exception, each
    holding its message as a string of its own."""

    def test_the_hierarchy_and_what_each_says(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <stdexcept>\n#include <string>\n"
            "struct ConfigError : std::runtime_error { int code; ConfigError(const std::string &m, int c) : std::runtime_error(m), code(c) {} };\n"
            "struct Mine : std::exception { const char *what() const noexcept override { return \"mine\"; } };\n"
            "int parse(int v) { if (v < 0) throw std::runtime_error(\"negative: \" + std::to_string(v)); return v; }\n"
            "int main() {\n"
            "    try { parse(-3); } catch (const std::exception &e) { printf(\"%s\\n\", e.what()); }\n"
            "    try { throw std::out_of_range(\"x\"); } catch (const std::logic_error &e) { printf(\"logic %s\\n\", e.what()); }\n"
            "    try { throw std::overflow_error(\"over\"); } catch (const std::runtime_error &e) { printf(\"%s\\n\", e.what()); }\n"
            "    try { throw ConfigError(\"missing key\", 7); } catch (const ConfigError &e) { printf(\"%s %d\\n\", e.what(), e.code); }\n"
            "    try { throw Mine(); } catch (const std::exception &e) { printf(\"%s\\n\", e.what()); }\n"
            "    try { throw std::exception(); } catch (const std::exception &e) { printf(\"%s\\n\", e.what()); }\n"
            "    std::runtime_error r(\"one\"); std::runtime_error r2 = r; r = std::runtime_error(\"two\");\n"
            "    printf(\"%s %s\\n\", r.what(), r2.what());\n"
            "    return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "negative: -3\nlogic x\nover\nmissing key 7\nmine\nstd::exception\ntwo one\n",
            )


class TheLibraryThrows(unittest.TestCase):
    """`at`, `substr`, `stoi` and the rest throw what libc++ throws, saying
    what libc++ says - where something can catch it."""

    def test_caught_with_libcxx_messages(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <stdexcept>\n#include <string>\n#include <vector>\n#include <map>\n"
            "int main() {\n"
            "    std::vector<int> v(2); std::string s = \"ab\"; std::map<int, int> m;\n"
            "    try { v.at(5); } catch (const std::out_of_range &e) { printf(\"[%s]\\n\", e.what()); }\n"
            "    try { s.substr(5); } catch (const std::out_of_range &e) { printf(\"[%s]\\n\", e.what()); }\n"
            "    try { m.at(3); } catch (const std::exception &e) { printf(\"[%s]\\n\", e.what()); }\n"
            "    try { std::stoi(\"x9\"); } catch (const std::invalid_argument &e) { printf(\"[%s]\\n\", e.what()); }\n"
            "    try { std::stoi(\"99999999999\"); } catch (const std::out_of_range &e) { printf(\"[%s]\\n\", e.what()); }\n"
            "    printf(\"%d %lu\\n\", std::stoi(\"-12abc\"), std::stoul(\"-1\"));\n"
            "    return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "[vector]\n[basic_string]\n[map::at:  key not found]\n"
                "[stoi: no conversion]\n[stoi: out of range]\n-12 18446744073709551615\n",
            )

    def test_nothing_to_catch_it_is_a_terminate_not_a_flag(self) -> None:
        # With no handler that could catch it, the throw is what C++ does
        # next - terminate - and nothing calling `at` is a function that can
        # throw: no flag tested after it, and none in the C at all.
        out = with_headers(
            "#include <vector>\n#include <cstdio>\n"
            "int main() { std::vector<int> v(2); while (v.at(0) < 3) { v.at(0) += 1; } printf(\"%d\\n\", v.at(0)); return 0; }\n"
        )
        self.assertNotIn("__py2bin_thrown", out)
        self.assertIn("__py2bin_uncaught", out)


class WhereAHandlerIsReached(unittest.TestCase):
    def test_a_try_in_a_loop_leaves_the_function_s_objects_alone(self) -> None:
        # The jump to a handler written in a loop body that declares nothing
        # took apart what the function had built before the loop: the vector
        # filled in the loop read as empty.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n#include <vector>\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "int main() { std::vector<std::string> log;\n"
            "    for (int i = 0; i < 4; i++) {\n"
            "        try { std::string s = \"item\" + std::to_string(i); if (i == 2) throw E(i); log.push_back(s); }\n"
            "        catch (const E &e) { log.push_back(\"error\" + std::to_string(e.c)); }\n"
            "    }\n"
            "    for (auto &s : log) printf(\"%s \", s.c_str()); printf(\"\\n\"); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "item0 item1 error2 item3 \n")

    def test_a_try_with_nothing_that_throws(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Noisy { int id; Noisy(int i) : id(i) {} ~Noisy() { printf(\"drop %d\\n\", id); } };\n"
            "int f(int x) { Noisy outer(1); try { Noisy inner(2); if (x > 0) return x * 10; } catch (...) { return -1; } return 0; }\n"
            "int main() { printf(\"%d\\n\", f(3)); printf(\"%d\\n\", f(0)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "drop 2\ndrop 1\n30\ndrop 2\ndrop 1\n0\n")


class ConstructorsThatThrow(unittest.TestCase):
    def test_what_was_built_is_taken_apart_and_nothing_else(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct Part { int id; Part(int i) : id(i) { if (i < 0) throw E(i); printf(\"part %d\\n\", id); } ~Part() { printf(\"unpart %d\\n\", id); } };\n"
            "struct Base { Base() { printf(\"base\\n\"); } ~Base() { printf(\"unbase\\n\"); } };\n"
            "struct Whole : Base { Part a; Part b; Part c; Whole(int x, int y) : a(1), b(x), c(3) { if (y < 0) throw E(y); printf(\"whole\\n\"); } ~Whole() { printf(\"unwhole\\n\"); } };\n"
            "int main() {\n"
            "    try { Whole w(-2, 1); printf(\"not reached\\n\"); } catch (const E &e) { printf(\"caught %d\\n\", e.c); }\n"
            "    try { Whole w(2, -9); printf(\"not reached\\n\"); } catch (const E &e) { printf(\"caught %d\\n\", e.c); }\n"
            "    return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "base\npart 1\nunpart 1\nunbase\ncaught -2\n"
                "base\npart 1\npart 2\npart 3\nunpart 3\nunpart 2\nunpart 1\nunbase\ncaught -9\n",
            )

    def test_new_of_one_that_throws_assigns_nothing(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct R { int v; R(int x) : v(x) { if (x < 0) throw E(x); } };\n"
            "int main() { R *ok = nullptr, *bad = nullptr;\n"
            "    try { ok = new R(1); bad = new R(-5); } catch (const E &e) { printf(\"caught %d\\n\", e.c); }\n"
            "    printf(\"%d %d\\n\", ok != nullptr, bad == nullptr); delete ok; return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "caught -5\n1 1\n")


class ThrowsThroughOperators(unittest.TestCase):
    """A lambda's body is its class's `operator()`, and a checked container's
    is an `operator[]`: a throw in either was never rewritten."""

    def test_lambdas_functors_and_subscripts(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <vector>\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct Checked { int d[3]; int &operator[](int i) { if (i < 0 || i >= 3) throw E(i); return d[i]; } };\n"
            "struct Limit { int most; int operator()(int x) const { if (x > most) throw E(x); return x * 2; } };\n"
            "int sum_of(Checked &c, int n) { int s = 0; for (int i = 0; i < n; i++) { s += c[i]; } return s; }\n"
            "int apply(const Limit &f, int x) { return f(x) + 1; }\n"
            "template <typename F> void each(std::vector<int> &v, F f) { for (int x : v) f(x); }\n"
            "int main() { Checked c; c.d[0] = 1; c.d[1] = 2; c.d[2] = 3; Limit lim{10}; int got = 0;\n"
            "    try { got += sum_of(c, 3); got += apply(lim, 4); got += sum_of(c, 5); } catch (const E &e) { got += e.c * 100; }\n"
            "    auto safe = [](int x) { try { if (x < 0) throw E(x); return x; } catch (const E &e) { return -e.c * 1000; } };\n"
            "    std::vector<int> v = {1, 2, 30, 4}; int seen = 0;\n"
            "    try { each(v, [&seen](int x) { if (x > 10) throw E(x); seen += x; }); } catch (const E &e) { got += e.c; }\n"
            "    printf(\"%d %d %d\\n\", got, seen, safe(-2)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "345 3 2000\n")

    def test_another_operator_that_throws_is_refused_by_name(self) -> None:
        with self.assertRaises(CppTranslationError) as caught:
            translate(
                "struct E { int c; };\n"
                "struct V { int x; V operator+(const V &o) const { if (o.x < 0) throw E{o.x}; V r; r.x = x + o.x; return r; } };\n"
                "int main() { V a; a.x = 1; V b; b.x = 2; V c = a + b; return c.x; }\n",
                "t.cpp",
            )
        self.assertIn("operator+", str(caught.exception))


class MethodsThatThrow(unittest.TestCase):
    def test_a_method_that_throws_reads_its_members(self) -> None:
        # `__py2bin_thrown = 1;` read as a declaration of a local `n` hid the
        # member `n` from every method that throws.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct E { int c; E(int v) : c(v) {} };\n"
            "struct A { int d[4]; int get(int i) { if (i > 3) throw E(i); return d[i]; } };\n"
            "struct B { int n; int &at(int i) { if (i > 3) throw E(i); return n; } };\n"
            "struct C { const char *names[2]; const char *name(int i) const { if (i > 1) throw E(i); return names[i]; } };\n"
            "int main() { A a; a.d[1] = 3; B b; b.n = 4; C c; c.names[0] = \"zero\"; c.names[1] = \"one\"; int t = 0;\n"
            "    try { b.at(0) += 1; t = a.get(1) + b.at(2); printf(\"%s \", c.name(1)); t += a.get(9); } catch (const E &e) { t += e.c * 100; }\n"
            "    try { c.name(5); } catch (const E &e) { t += e.c * 10000; }\n"
            "    printf(\"%d\\n\", t); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "one 50908\n")


class ATemporaryBuiltWhereItIsWritten(unittest.TestCase):
    def test_a_return_after_an_if_in_a_method(self) -> None:
        # A block lifted out of a method stood in its text as a mark the
        # statement reader stepped over: the `Name` was built at the top of
        # the method, before the `if`, from the `k` it had not yet changed.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Name { int n; Name(int v) : n(v) { printf(\"make %d\\n\", v); } };\n"
            "struct Maker { int base; Name make(int k) { if (k < 0) { k = 0; } return Name(base + k); } };\n"
            "int main() { Maker m; m.base = 100; Name a = m.make(-5); printf(\"%d\\n\", a.n); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "make 100\n100\n")


class PointersToABaseInAList(unittest.TestCase):
    def test_an_array_of_base_pointers_given_derived_ones(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Shape { virtual ~Shape() {} virtual int area() const = 0; };\n"
            "struct Sq : Shape { int s; Sq(int v) : s(v) {} int area() const override { return s * s; } };\n"
            "struct Tri : Shape { int area() const override { return 3; } };\n"
            "int main() { Sq a(2); Tri t; Shape *all[] = {&a, &t, new Sq(5)}; int sum = 0;\n"
            "    for (Shape *s : all) sum += s->area(); printf(\"%d\\n\", sum); delete all[2]; return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "32\n")

    def test_deleting_through_an_element_runs_the_destructor(self) -> None:
        # The walk read `delete all[2];` as a declaration of two, and the
        # `delete` itself freed the storage without a destructor - the type
        # of an element of a listed array was not known.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Shape { virtual ~Shape() { printf(\"~Shape\\n\"); } };\n"
            "struct Sq : Shape { int s; Sq(int v) : s(v) {} ~Sq() { printf(\"~Sq %d\\n\", s); } };\n"
            "int main() { Shape *all[] = {new Sq(5), new Sq(6), new Sq(7)}; int n = 0;\n"
            "    for (Shape *s : all) { n++; } delete all[0]; Shape *p = all[1]; delete p;\n"
            "    printf(\"%d\\n\", n); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "~Sq 5\n~Shape\n~Sq 6\n~Shape\n3\n")


_COUNTED_V = (
    "#include <cstdio>\n"
    "static int live = 0;\n"
    "struct V { int x; V() : x(0) { live++; printf(\"default\\n\"); } V(int v) : x(v) { live++; printf(\"make %d\\n\", x); }\n"
    "    V(const V &o) : x(o.x) { live++; printf(\"copy %d\\n\", x); } V &operator=(const V &o) { x = o.x; printf(\"assign %d\\n\", x); return *this; }\n"
    "    ~V() { live--; printf(\"drop %d\\n\", x); }\n"
    "    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };\n"
)


class DeclarationsFilledByACall(unittest.TestCase):
    """`V t = f();` - the object is what the call builds, nothing more.

    From a free function it was default-built first and built again over
    that; from a method or an operator it was never taken apart.
    """

    def test_each_shape_builds_one_object_and_takes_it_apart(self) -> None:
        printed = _built_and_run(
            _COUNTED_V
            + "V twice(const V &a) { return V(a.x * 2); }\n"
            "int main() { V a(1), b(2);\n"
            "    { V t = twice(a); V u = a.doubled(); V s = a + b; printf(\"in %d %d %d\\n\", t.x, u.x, s.x); }\n"
            "    printf(\"live %d\\n\", live); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "make 1\nmake 2\nmake 2\nmake 2\nmake 3\nin 2 2 3\n"
                "drop 3\ndrop 2\ndrop 2\nlive 2\ndrop 2\ndrop 1\n",
            )


class AnswersBuiltWhereTheyGo(unittest.TestCase):
    """C++17 builds a returned temporary in the caller's room, and clang does
    the same with a local every `return` names - no copy either way."""

    def test_a_temporary_and_a_named_local(self) -> None:
        printed = _built_and_run(
            _COUNTED_V
            + "V pick(int k) { if (k < 0) return V(0); return V(k * 3); }\n"
            "V make(int k) { V t(k); t.x++; return t; }\n"
            "struct Maker { int base; V made(int k) const { V r(base + k); return r; } };\n"
            "int main() { { V p = pick(2); V q = pick(-1); V m = make(4); Maker mk{100}; V n = mk.made(1);\n"
            "    printf(\"in %d %d %d %d\\n\", p.x, q.x, m.x, n.x); } printf(\"live %d\\n\", live); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "make 6\nmake 0\nmake 4\nmake 101\nin 6 0 5 101\n"
                "drop 101\ndrop 5\ndrop 0\ndrop 6\nlive 0\n",
            )

    def test_a_parameter_is_copied_and_taken_apart(self) -> None:
        # Never the caller's room - and taken apart when the function ends,
        # which it never was.
        printed = _built_and_run(
            _COUNTED_V
            + "V pass(V p) { p.x += 10; return p; }\n"
            "int main() { V a(1); { V r = pass(a); printf(\"in %d %d\\n\", r.x, a.x); } printf(\"live %d\\n\", live); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "make 1\ncopy 1\ncopy 11\ndrop 11\nin 11 1\ndrop 11\nlive 1\ndrop 1\n",
            )


class TemporariesEndWithTheirStatement(unittest.TestCase):
    """A temporary is taken apart at the end of the full expression that made
    it. Kept to the end of its scope, two handed to a function were still
    alive when the program printed how many were."""

    def test_arguments_assignments_chains_and_containers(self) -> None:
        printed = _built_and_run(
            _COUNTED_V
            + "#include <vector>\n"
            "int take(const V &v) { return v.x; }\n"
            "V twice(const V &a) { return V(a.x * 2); }\n"
            "int main() { V a(3);\n"
            "    int n = take(V(7)) + take(V(8)); printf(\"n %d live %d\\n\", n, live);\n"
            "    V t(0); t = twice(a); printf(\"live %d\\n\", live);\n"
            "    { V c = twice(a).doubled(); printf(\"in %d live %d\\n\", c.x, live); }\n"
            "    { std::vector<V> v; v.reserve(2); v.push_back(twice(a)); printf(\"size %d live %d\\n\", (int)v.size(), live); }\n"
            "    printf(\"live %d\\n\", live); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "make 3\nmake 7\nmake 8\ndrop 8\ndrop 7\nn 15 live 1\n"
                "make 0\nmake 6\nassign 6\ndrop 6\nlive 2\n"
                "make 6\nmake 12\ndrop 6\nin 12 live 3\ndrop 12\n"
                "make 6\ncopy 6\ndrop 6\nsize 1 live 3\ndrop 6\nlive 2\ndrop 6\ndrop 3\n",
            )


class TheEntryPointsArguments(unittest.TestCase):
    def test_main_is_handed_argc_and_argv(self) -> None:
        import platform
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "program.cpp"
            entry.write_text(
                "#include <cstdio>\n#include <string>\n"
                "int main(int argc, char **argv) { std::string all;\n"
                "    for (int i = 1; i < argc; i++) { all += argv[i]; all += \"|\"; }\n"
                "    printf(\"%d [%s]\\n\", argc, all.c_str()); return 0; }\n",
                encoding="utf-8",
            )
            artifact = root / "program"
            compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
            if sys.platform != "darwin" or platform.machine() != "arm64":
                return
            ran = subprocess.run(
                [str(artifact), "a", "b c", "d"], capture_output=True, text=True
            )
            self.assertEqual(ran.stdout, "4 [a|b c|d|]\n")

    def test_built_on_windows_from_the_command_line(self) -> None:
        # Once refused by name. Windows hands a program one string, so the
        # `main` it starts asks for it, splits it and calls this one.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "program.cpp"
            entry.write_text(
                "int main(int argc, char **argv) { return argc; }\n", encoding="utf-8"
            )
            built = root / "program.exe"
            compile_c_native(entry, built, target="windows-x86_64", clean=True)
            self.assertIn(b"GetCommandLineA", built.read_bytes())


class PlacementWithSeveralConstructors(unittest.TestCase):
    def test_the_constructor_is_chosen_as_a_declaration_chooses_it(self) -> None:
        # Named without its overload's suffix, `new (room) V(k)` called a
        # function that does not exist wherever V had two constructors.
        printed = _built_and_run(
            "#include <cstdio>\n#include <new>\n#include <cstdlib>\n"
            "struct V { int x; V(int v) : x(v) { printf(\"make %d\\n\", x); } V(const V &o) : x(o.x) {} ~V() { printf(\"drop %d\\n\", x); } };\n"
            "struct M { int base; void fill(V *room, int k) { new (room) V(base + k); } };\n"
            "int main() { V *a = (V *)malloc(sizeof(V)); M m{100}; m.fill(a, 1); printf(\"%d\\n\", a->x); a->~V(); free(a); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "make 101\n101\ndrop 101\n")


class AMethodsOwnCallFillsADeclaration(unittest.TestCase):
    def test_a_call_on_this_without_this(self) -> None:
        # `V got = make(k);` inside a member: written with no receiver, the
        # call was given no room to fill.
        printed = _built_and_run(
            _COUNTED_V
            + "struct Maker { int base; V make(int k) const { return V(base + k); }\n"
            "    int both(int k) const { V got = make(k); return got.x; } };\n"
            "int main() { Maker m{100}; printf(\"%d\\n\", m.both(2)); printf(\"live %d\\n\", live); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "make 102\ndrop 102\n102\nlive 0\n")


class PointersThatAreNotTheirObjects(unittest.TestCase):
    """A pointer the program declared, an array, and a reference C carries as
    a pointer are three things, and only the reference is its object."""

    def test_the_guard_a_copy_assignment_opens_with(self) -> None:
        # `this != &o` called the class's own operator!= on the object and its
        # source, so `a = a;` copied and printed what the operator prints.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct V { int x; int copies; V() : x(0), copies(0) {}\n"
            "  bool operator==(const V &o) const { printf(\"eq \"); return x == o.x; }\n"
            "  bool operator!=(const V &o) const { printf(\"ne \"); return x != o.x; }\n"
            "  V &operator=(const V &o) { if (this != &o) { x = o.x; copies = copies + 1; } return *this; }\n"
            "  bool same(const V &o) const { return this == &o; } };\n"
            "int main() { V a, b; a.x = 1; b.x = 1; a = b; a = a;\n"
            "  printf(\"%d %d %d %d\\n\", a.copies, (int)a.same(a), (int)a.same(b), (int)(a == b)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "eq 1 1 0 1\n")

    def test_a_pointer_compared_with_null(self) -> None:
        # `p == nullptr` called operator== with a null pointer as the object
        # to compare with, and the program crashed reading through it.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct V { int x; bool operator==(const V &o) const { printf(\"eq \"); return x == o.x; } };\n"
            "int main() { V a; a.x = 3; V *p = &a; V *q = nullptr;\n"
            "  printf(\"%d %d %d\\n\", (int)(p == nullptr), (int)(q == nullptr), (int)(p == &a)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "0 1 1\n")

    def test_equality_that_asks_whether_it_is_itself(self) -> None:
        # `this == &o` inside operator== called operator== again, until the
        # stack ran out.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Id { int v; bool operator==(const Id &o) const { return this == &o || v == o.v; } };\n"
            "int main() { Id a; a.v = 1; Id c; c.v = 1; Id b; b.v = 2;\n"
            "  printf(\"%d %d %d\\n\", (int)(a == a), (int)(a == c), (int)(a == b)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1 1 0\n")

    def test_a_string_pointer_moved_and_indexed(self) -> None:
        # `p + 2` on a `string *` was the string's own `+`, appending the
        # character 2; `p[2][1]` was left as a subscript of a struct.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "int main() { std::string s[3] = {\"one\", \"three\", \"fifteen\"}; std::string *p = s;\n"
            "  printf(\"%s %s %c %ld\\n\", p[1].c_str(), (p + 2)->c_str(), p[2][1], (long)((p + 2) - p)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "three fifteen i 2\n")

    def test_an_array_of_strings_added_and_compared(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "int main() { std::string s[3] = {\"zz\", \"aa\", \"mmm\"}; std::string joined = s[0] + s[1];\n"
            "  printf(\"%lu %s %d %c\\n\", s[2].size(), joined.c_str(), (int)(s[0] < s[1]), s[2][0]); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3 zzaa 0 m\n")

    def test_an_array_of_a_class_with_a_subscript(self) -> None:
        # The declaration `V arr[3];` itself was written as a call of the
        # class's operator[].
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct V { int x; V operator+(const V &o) const { V r; r.x = x + o.x; return r; }\n"
            "  int operator[](int k) const { return x * 10 + k; } };\n"
            "int main() { V arr[3]; arr[0].x = 5; arr[1].x = 7; arr[2].x = 9; V *p = arr; V *q = p + 2;\n"
            "  V sum = p[0] + p[1]; printf(\"%d %d %ld\\n\", sum.x, p[1][3], (long)(q - p)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "12 73 2\n")

    def test_the_address_of_an_element_handed_to_a_template(self) -> None:
        # `&s[0]` read as the address of a character, so the template was
        # copied out for `char` and handed string pointers.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "template <typename T> int before(T *a, T *b) { return a < b; }\n"
            "int main() { std::string s[3] = {\"zz\", \"aa\", \"mm\"};\n"
            "  printf(\"%d %d\\n\", before(&s[0], &s[2]), before(&s[2], &s[0])); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1 0\n")

    def test_a_method_called_through_a_dereference(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "struct Box { int v; int get() const { return v; } };\n"
            "int main() { Box b; b.v = 4; Box *pb = &b; std::string s = \"hey\"; std::string *ps = &s;\n"
            "  printf(\"%d %lu %s\\n\", (*pb).get(), (*ps).size(), (ps + 0)->c_str()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "4 3 hey\n")

    def test_an_array_of_containers(self) -> None:
        # `rows[1].size()` on an array of vectors is the vector's size, not
        # the size of a string reached through the vector's operator[].
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n#include <vector>\n"
            "int main() { std::vector<std::string> rows[2]; rows[1].push_back(\"ab\"); rows[1].push_back(\"cde\");\n"
            "  std::vector<int> v; v.push_back(4); v.push_back(5); std::vector<int> *pv = &v;\n"
            "  printf(\"%lu %lu %c %d %d\\n\", rows[1].size(), rows[1][1].size(), rows[1][0][1], (*pv)[1], pv[0][0]); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "2 3 b 5 4\n")

    def test_an_array_parameter_is_a_pointer(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "static unsigned long widest(const std::string arr[], int n) { unsigned long best = 0;\n"
            "  for (int i = 0; i < n; ++i) { if (arr[i].size() > best) { best = arr[i].size(); } } return best; }\n"
            "int main() { std::string s[3] = {\"a\", \"bbb\", \"cc\"}; printf(\"%lu\\n\", widest(s, 3)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3\n")

    def test_a_free_function_answering_an_element_by_reference(self) -> None:
        # `return shelf[i];` handed back the element where its head says the
        # address of one.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n#include <vector>\n"
            "static std::vector<std::string> shelf;\n"
            "static std::string &at(int i) { return shelf[i]; }\n"
            "int main() { shelf.push_back(\"x\"); shelf.push_back(\"yy\"); at(1) += \"!\";\n"
            "  printf(\"%lu %c %s\\n\", at(1).size(), at(1)[0], shelf[1].c_str()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3 y yy!\n")

    def test_a_grid_of_objects(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "struct C { int v; C operator+(const C &o) const { C r; r.v = v + o.v; return r; }\n"
            "  void set(int x) { v = x; } };\n"
            "int main() { C grid[2][3]; for (int i = 0; i < 2; ++i) { for (int j = 0; j < 3; ++j) { grid[i][j].set(i * 10 + j); } }\n"
            "  C sum = grid[1][2] + grid[0][1]; std::string names[2][2] = {{\"a\", \"b\"}, {\"c\"}};\n"
            "  printf(\"%d [%s][%s]\\n\", sum.v, names[1][0].c_str(), names[1][1].c_str()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "13 [c][]\n")

    def test_a_brace_list_half_nested_is_refused(self) -> None:
        with self.assertRaises(CppTranslationError) as caught:
            _built_and_run(
                "#include <string>\n"
                "int main() { std::string names[2][2] = {{\"a\", \"b\"}, \"c\", \"d\"}; return 0; }\n"
            )
        self.assertIn("brace list of `names`", str(caught.exception))


class TheContainerAdapters(unittest.TestCase):
    """`<stack>` and `<queue>`, the `<deque>` under them, and what they need."""

    _COUNTED = (
        "#include <cstdio>\n"
        "struct T { int v; T(int x) : v(x) { printf(\"make %d\\n\", v); }\n"
        "  T(const T &o) : v(o.v) { printf(\"copy %d\\n\", v); }\n"
        "  T &operator=(const T &o) { printf(\"assign %d<-%d\\n\", v, o.v); v = o.v; return *this; }\n"
        "  ~T() { printf(\"drop %d\\n\", v); }\n"
        "  bool operator<(const T &o) const { return v < o.v; } };\n"
    )

    def test_a_deque_keeps_an_element_where_it_was_built(self) -> None:
        # The deque assigned each element into storage nothing had built, and
        # moved them all when it grew; a reference to the front went stale.
        printed = _built_and_run(
            self._COUNTED + "#include <deque>\n"
            "int main() { { std::deque<T> d; d.push_back(T(1)); d.push_front(T(2)); T &first = d.front();\n"
            "  for (int i = 3; i < 300; ++i) { d.push_back(T(i)); }\n"
            "  while (d.size() > 2) { d.pop_back(); } printf(\"still %d\\n\", first.v); } return 0; }\n"
        )
        if printed is not None:
            lines = printed.splitlines()
            self.assertEqual(lines[:6], ["make 1", "copy 1", "drop 1", "make 2", "copy 2", "drop 2"])
            self.assertEqual(lines[-3:], ["still 2", "drop 2", "drop 1"])
            self.assertEqual(sum(1 for one in lines if one.startswith("copy")), 299)
            self.assertNotIn("assign", printed)

    def test_a_stack_and_a_queue(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <stack>\n#include <queue>\n#include <string>\n#include <vector>\n"
            "int main() { std::stack<int> s; for (int i = 0; i < 5; ++i) { s.push(i * i); } s.pop();\n"
            "  std::stack<std::string, std::vector<std::string> > w; w.push(\"a\"); w.push(\"bb\"); w.top() += \"!\";\n"
            "  std::queue<std::string> q; q.push(\"x\"); q.push(\"y\"); q.pop();\n"
            "  printf(\"%d %lu %s %s %lu\\n\", s.top(), s.size(), w.top().c_str(), q.front().c_str(), q.size()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "9 4 bb! y 1\n")

    def test_a_priority_queue_in_three_orders(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <queue>\n#include <vector>\n#include <functional>\n"
            "struct Job { int pri; int id; };\n"
            "struct ByPri { bool operator()(const Job &a, const Job &b) const { return a.pri < b.pri; } };\n"
            "int main() { int xs[] = {5, 1, 8, 3, 9, 2, 8};\n"
            "  std::priority_queue<int> big; std::priority_queue<int, std::vector<int>, std::greater<int> > small;\n"
            "  for (int x : xs) { big.push(x); small.push(x); }\n"
            "  while (!big.empty()) { printf(\"%d\", big.top()); big.pop(); } printf(\" \");\n"
            "  while (!small.empty()) { printf(\"%d\", small.top()); small.pop(); } printf(\" \");\n"
            "  std::priority_queue<Job, std::vector<Job>, ByPri> jobs;\n"
            "  for (int i = 0; i < 8; ++i) { Job j; j.pri = (i * 7) % 4; j.id = i; jobs.push(j); }\n"
            "  while (!jobs.empty()) { printf(\"%d\", jobs.top().id); jobs.pop(); } printf(\"\\n\"); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "9885321 1235889 15263740\n")

    def test_what_a_priority_queue_copies_and_takes_apart(self) -> None:
        printed = _built_and_run(
            self._COUNTED + "#include <queue>\n"
            "int main() { { std::priority_queue<T> p; p.push(T(5)); p.push(T(9)); p.pop(); printf(\"top %d\\n\", p.top().v); } return 0; }\n"
        )
        if printed is not None:
            # libc++'s order: the vector grows (the new element copied in
            # first, the old one moved after it), then `push_heap` holds the
            # one it moves in a temporary - and `pop_heap` does the same.
            self.assertEqual(
                printed,
                "make 5\ncopy 5\ndrop 5\nmake 9\ncopy 9\ncopy 5\ndrop 5\n"
                "copy 9\nassign 9<-5\nassign 5<-9\ndrop 9\ndrop 9\n"
                "copy 9\nassign 9<-5\nassign 5<-9\ndrop 9\ndrop 9\n"
                "top 5\ndrop 5\n",
            )

    def test_a_template_argument_left_to_its_default(self) -> None:
        # The head `template <typename T, typename H = Box<T> >` was not read
        # as a template at all, and the class came out with `T` in it.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "template <typename T> struct Box { T v; Box() : v(0) {} void put(const T &x) { v = x; } T get() const { return v; } };\n"
            "template <typename T> struct Twice { T v; Twice() : v(0) {} void put(const T &x) { v = x * 2; } T get() const { return v; } };\n"
            "template <typename T, typename H = Box<T> > class W { public: H held; void put(const T &x) { held.put(x); } T get() const { return held.get(); } };\n"
            "template <typename T, int N = 4> struct Buf { T items[N]; int room() const { return N; } };\n"
            "int main() { W<int> a; W<int, Twice<int> > b; Buf<char> c; Buf<char, 9> d; a.put(3); b.put(3);\n"
            "  printf(\"%d %d %d %d\\n\", a.get(), b.get(), c.room(), d.room()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "3 6 4 9\n")

    def test_a_default_on_a_function_template_is_refused(self) -> None:
        with self.assertRaises(CppTranslationError) as caught:
            _built_and_run(
                "template <typename T, typename U = int> U conv(T x) { return (U)x; }\n"
                "int main() { return conv(2.5); }\n"
            )
        self.assertIn("default template argument on a function template", str(caught.exception))

    def test_a_temporary_a_loop_condition_asks_for(self) -> None:
        # Made once in front of the loop, the value the condition was handed
        # never changed, and the loop never ended.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct Below { int limit; bool ok(const int &x) const { return x < limit; } };\n"
            "static bool small(const int &x) { return x < 20; }\n"
            "int main() { Below b; b.limit = 10; int i = 0; while (b.ok(i * 2)) { ++i; if (i > 99) { return 1; } }\n"
            "  int j = 0; do { ++j; } while (b.ok(j + 3)); int k; for (k = 0; small(k * 3); ++k) { }\n"
            "  printf(\"%d %d %d\\n\", i, j, k); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "5 7 7\n")


class LoopsWhoseHeadsMakeObjects(unittest.TestCase):
    """An object a loop's condition makes is made on every pass, and taken
    apart before the body - the end of the full expression."""

    def test_a_while_asks_its_question_every_time(self) -> None:
        # Made once, in front of the loop, `next(s, i)` was the first
        # character on every pass and the loop never ended.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "static int calls = 0;\n"
            "static std::string next(const std::string &s, int i) { ++calls; return s.substr(i, 1); }\n"
            "int main() { std::string s = \"abcdxyz\"; int i = 0;\n"
            "  while (next(s, i) != \"x\") { ++i; if (i > 50) { return 1; } }\n"
            "  int j; for (j = 0; s.substr(j, 1) != \"y\"; ++j) { }\n"
            "  int k = 0; do { ++k; } while (s.substr(k, 2) != \"dx\" && k < 50);\n"
            "  printf(\"%d %d %d %d\\n\", i, j, k, calls); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "4 5 3 5\n")

    def test_what_the_condition_makes_goes_before_the_body(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct T { int v; T(int x) : v(x) { printf(\"make %d\\n\", v); }\n"
            "  T(const T &o) : v(o.v) { printf(\"copy %d\\n\", v); } ~T() { printf(\"drop %d\\n\", v); }\n"
            "  bool small() const { return v < 2; } };\n"
            "static T at(int i) { return T(i); }\n"
            "int main() { int i = 0; while (at(i).small()) { printf(\"body %d\\n\", i); ++i; }\n"
            "  for (int k = 0; at(k).v < 3; ++k) { if (k == 1) { continue; } printf(\"k %d\\n\", k); } return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "make 0\ndrop 0\nbody 0\nmake 1\ndrop 1\nbody 1\nmake 2\ndrop 2\n"
                "make 0\ndrop 0\nk 0\nmake 1\ndrop 1\nmake 2\ndrop 2\nk 2\nmake 3\ndrop 3\n",
            )


class ListsAndIterators(unittest.TestCase):
    """`<list>` as libc++ has it, and ranges walked by their iterators."""

    def test_a_list_of_a_class(self) -> None:
        # The node held the element by value and was laid out above the
        # element's own class, which C does not take.
        printed = _built_and_run(
            "#include <cstdio>\n#include <list>\n"
            "struct T { int v; T(int x) : v(x) { printf(\"make %d\\n\", v); }\n"
            "  T(const T &o) : v(o.v) { printf(\"copy %d\\n\", v); } ~T() { printf(\"drop %d\\n\", v); } };\n"
            "int main() { { std::list<T> l; l.push_back(T(1)); l.push_front(T(2)); l.pop_back(); printf(\"size %lu\\n\", l.size()); } return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "make 1\ncopy 1\ndrop 1\nmake 2\ncopy 2\ndrop 2\ndrop 1\nsize 1\ndrop 2\n",
            )

    def test_a_list_sorted_and_edited_through_its_iterators(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <list>\n#include <string>\n"
            "static int compared = 0;\n"
            "struct ByLen { bool operator()(const std::string &a, const std::string &b) const { ++compared; return a.size() < b.size(); } };\n"
            "int main() { std::list<int> l; for (int i = 0; i < 8; ++i) { l.push_back((i * 7) % 5); }\n"
            "  l.sort(); l.unique(); l.reverse();\n"
            "  std::list<int>::iterator it = l.begin(); ++it; it = l.insert(it, 42);\n"
            "  for (std::list<int>::iterator j = l.begin(); j != l.end(); ) { if (*j == 0) { j = l.erase(j); } else { ++j; } }\n"
            "  for (int x : l) { printf(\"%d \", x); }\n"
            "  std::list<std::string> w; const char *names[] = {\"pear\", \"fig\", \"banana\", \"kiwi\", \"apple\"};\n"
            "  for (const char *n : names) { w.push_back(n); } w.sort(ByLen());\n"
            "  for (auto &s : w) { printf(\"%s \", s.c_str()); } printf(\"%d\\n\", compared); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "4 42 3 2 1 fig pear kiwi apple banana 6\n")

    def test_a_map_walked_by_range(self) -> None:
        # Walked by index, `m[0]` asked the map for the key 0.
        printed = _built_and_run(
            "#include <cstdio>\n#include <map>\n#include <set>\n#include <string>\n"
            "int main() { std::map<int, int> m; m[30] = 3; m[10] = 1; m[20] = 2; int sum = 0;\n"
            "  for (auto &kv : m) { sum += kv.first * kv.second; }\n"
            "  std::map<std::string, int> w; w[\"b\"] = 2; w[\"a\"] = 1;\n"
            "  for (const auto &kv : w) { printf(\"%s=%d \", kv.first.c_str(), kv.second); }\n"
            "  std::set<int> s; s.insert(5); s.insert(2); for (int x : s) { printf(\"%d \", x); }\n"
            "  printf(\"%d\\n\", sum); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "a=1 b=2 2 5 140\n")

    def test_a_comparison_built_where_it_is_handed_over(self) -> None:
        # `Desc()` has no constructor, and was left as a call of a function
        # nothing declares.
        printed = _built_and_run(
            "#include <cstdio>\n#include <algorithm>\n#include <vector>\n"
            "struct Desc { bool operator()(int a, int b) const { return a > b; } };\n"
            "int main() { std::vector<int> v; v.push_back(3); v.push_back(9); v.push_back(1);\n"
            "  std::sort(v.begin(), v.end(), Desc());\n"
            "  printf(\"%d %d %d %d\\n\", v[0], v[1], v[2], (int)Desc()(2, 1)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "9 3 1 1\n")

    def test_what_an_iterator_reaches_is_compared_not_the_iterator(self) -> None:
        # `*j == 7` was written as `*(j == 7)`: the iterator's own `==`,
        # handed a 7 where another iterator goes.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct It { int *at; int &operator*() { return *at; }\n"
            "  bool operator==(const It &o) const { return at == o.at; } };\n"
            "int main() { int v = 7; It j; j.at = &v; It k = j;\n"
            "  printf(\"%d %d\\n\", (int)(*j == 7), (int)(j == k)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1 1\n")

    def test_a_range_over_a_class_with_only_iterators(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct It { int *at; int &operator*() { return *at; } It &operator++() { ++at; return *this; }\n"
            "  bool operator!=(const It &o) const { return at != o.at; } };\n"
            "struct Three { int v[3]; It begin() { It i; i.at = v; return i; } It end() { It i; i.at = v + 3; return i; } };\n"
            "int main() { Three t; t.v[0] = 1; t.v[1] = 2; t.v[2] = 4; int sum = 0; for (int x : t) { sum += x; }\n"
            "  printf(\"%d\\n\", sum); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "7\n")


class TheLibraryFilledIn(unittest.TestCase):
    """<cmath>, <limits>, <optional>, <memory>, aggregates and bindings."""

    def test_the_rest_of_cmath_from_the_platform(self) -> None:
        # `log10` and the rest were declared nowhere; INFINITY and isnan
        # were not defined at all.
        printed = _built_and_run(
            "#include <cstdio>\n#include <cmath>\n"
            "int main() { printf(\"%.17g %.17g %.17g %.17g\\n\", std::log10(0.7), std::cbrt(2.9), std::asin(0.3), std::erf(0.5));\n"
            "  printf(\"%d %d %d %.3f\\n\", (int)std::isnan(NAN), (int)std::isinf(-INFINITY), (int)std::signbit(-0.0), M_PI); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed,
                "-0.15490195998574319 1.4260431471424087 0.30469265401539747 0.52049987781304652\n"
                "1 1 1 3.142\n",
            )

    def test_numeric_limits(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <limits>\n"
            "int main() { printf(\"%d %u %lld %d %d %g %d\\n\", std::numeric_limits<int>::min(), std::numeric_limits<unsigned>::max(),\n"
            "  std::numeric_limits<long long>::max(), std::numeric_limits<unsigned>::digits, std::numeric_limits<double>::digits,\n"
            "  std::numeric_limits<float>::epsilon(), (int)(std::numeric_limits<double>::infinity() > 1e308)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(
                printed, "-2147483648 4294967295 9223372036854775807 32 53 1.19209e-07 1\n"
            )

    def test_a_number_given_nothing_is_zero(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\ntemplate <typename T> T zero() { return T(); }\n"
            "int main() { int a = int(); double d = double(); printf(\"%d %g %d %g\\n\", a, d, zero<int>(), zero<double>()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "0 0 0 0\n")

    def test_an_optional_answered_empty(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <optional>\n#include <string>\n"
            "static std::optional<int> half(int x) { if (x % 2) { return std::nullopt; } return x / 2; }\n"
            "int main() { std::optional<int> a = half(8), b = half(3); std::optional<std::string> s; s = std::string(\"hi\");\n"
            "  printf(\"%d %d %d %s\\n\", *a, (int)b.has_value(), b.value_or(-1), s->c_str()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "4 0 -1 hi\n")

    def test_shared_ownership_ends_with_the_last_owner(self) -> None:
        # Never counted, the object was never destroyed.
        printed = _built_and_run(
            "#include <cstdio>\n#include <memory>\n"
            "struct N { int id; N(int i) : id(i) {} ~N() { printf(\"drop %d\\n\", id); } };\n"
            "int main() { { std::shared_ptr<N> a = std::make_shared<N>(1); { std::shared_ptr<N> b = a; printf(\"%ld\\n\", a.use_count()); }\n"
            "  printf(\"%ld\\n\", a.use_count()); a.reset(new N(2)); printf(\"reset\\n\"); } return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "2\n1\ndrop 1\nreset\ndrop 2\n")

    def test_a_holder_of_a_base_built_from_a_derived_one(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <memory>\n"
            "struct B { virtual ~B() { printf(\"~B\\n\"); } virtual int id() const { return 1; } };\n"
            "struct D : B { ~D() { printf(\"~D\\n\"); } int id() const { return 2; } };\n"
            "int main() { std::unique_ptr<B> p(new D()); std::unique_ptr<B> q = std::make_unique<D>();\n"
            "  printf(\"%d %d\\n\", p->id(), q->id()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "2 2\n~D\n~B\n~D\n~B\n")

    def test_aggregates_of_strings_in_lists(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n#include <vector>\n"
            "struct P { std::string name; int age; };\nstruct Team { std::string title; std::vector<P> people; };\n"
            "int main() { Team t{\"blue\", {}}; t.people.push_back({\"Cy\", 7}); std::vector<P> more = {{\"Di\", 1}, {\"Ed\", 2}};\n"
            "  t.people[0].name = \"Cyd\";\n"
            "  printf(\"%s %s %d %s %lu\\n\", t.title.c_str(), t.people[0].name.c_str(), t.people[0].age, more[1].name.c_str(), more.size()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "blue Cyd 7 Ed 2\n")

    def test_bindings_name_members_of_one_object(self) -> None:
        # Bound as copies, `auto &[x, y] = p; x = 7;` changed nothing.
        printed = _built_and_run(
            "#include <cstdio>\n#include <map>\n#include <string>\n"
            "struct P { int a; double b; };\n"
            "int main() { P p; p.a = 1; p.b = 2.5; auto &[x, y] = p; x = 7; auto [c, d] = p; c = 100;\n"
            "  std::map<std::string, int> m; m[\"one\"] = 1; for (auto &[k, v] : m) { v *= 10; }\n"
            "  printf(\"%d %.1f %d %d\\n\", p.a, p.b, c, m[\"one\"]); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "7 2.5 100 10\n")

    def test_a_stream_answered_from_a_chain(self) -> None:
        printed = _built_and_run(
            "#include <ostream>\n#include <iostream>\nstruct P { int x; };\n"
            "std::ostream &operator<<(std::ostream &o, const P &p) { return o << \"P(\" << p.x << \")\"; }\n"
            "int main() { P p; p.x = 3; std::cout << p << std::endl; return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "P(3)\n")


class IteratorsTraitsAndThrownAwayAnswers(unittest.TestCase):
    """Output iterators that are classes, traits of traits, and answers no one
    keeps."""

    def test_copy_and_transform_into_an_inserter(self) -> None:
        # The algorithms took their output as `U *`, and the inserter's `=`
        # took an `int`, whatever the container held.
        printed = _built_and_run(
            "#include <cstdio>\n#include <algorithm>\n#include <iterator>\n#include <string>\n#include <vector>\n#include <cctype>\n"
            "int main() { std::vector<std::string> names = {\"a\", \"b\"}, more; std::copy(names.begin(), names.end(), std::back_inserter(more));\n"
            "  std::string s = \"Hello\", up; std::transform(s.begin(), s.end(), std::back_inserter(up), toupper);\n"
            "  printf(\"%lu %s %s\\n\", more.size(), more[1].c_str(), up.c_str()); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "2 b HELLO\n")

    def test_an_answer_no_one_keeps(self) -> None:
        # Called as a statement, the function was handed no room for what it
        # answers.
        printed = _built_and_run(
            "#include <cstdio>\n#include <string>\n"
            "struct N { int v; N(int x) : v(x) {} N(const N &o) : v(o.v) {} ~N() { printf(\"drop %d\\n\", v); } };\n"
            "static std::string make() { printf(\"made\\n\"); return \"x\"; }\nstatic N build(int k) { return N(k); }\n"
            "int main() { make(); build(3); printf(\"end\\n\"); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "made\ndrop 3\nend\n")

    def test_a_trait_asked_of_what_another_answers(self) -> None:
        # `remove_reference<long &>::type` was compared with `long` as text,
        # and `is_same` answered false.
        printed = _built_and_run(
            "#include <cstdio>\n#include <type_traits>\n"
            "int main() { printf(\"%d %d %d %d\\n\", (int)std::is_same<std::remove_reference<long &>::type, long>::value,\n"
            "  (int)std::is_same<std::remove_const<const int>::type, int>::value, (int)std::is_arithmetic<double>::value,\n"
            "  (int)std::is_same<std::decay<const long &>::type, int>::value); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "1 1 1 0\n")


class InitializerLists(unittest.TestCase):
    """A brace list handed where an `initializer_list<T>` goes."""

    def test_a_list_to_a_constructor_a_method_and_a_function(self) -> None:
        # `<initializer_list>` was a header py2bin did not have, and a brace
        # list on a class with a constructor was that many arguments.
        printed = _built_and_run(
            "#include <cstdio>\n#include <initializer_list>\n#include <string>\n#include <vector>\n"
            "struct Names { std::vector<std::string> all;\n"
            "  Names(std::initializer_list<std::string> given) { for (const std::string &s : given) { all.push_back(s); } }\n"
            "  void add(std::initializer_list<int> lengths) { for (int n : lengths) { all.push_back(std::string(n, '*')); } } };\n"
            "static double mean(std::initializer_list<double> xs) { double t = 0; for (double x : xs) { t += x; } return xs.size() ? t / xs.size() : 0; }\n"
            "int main() { Names n = {\"ann\", \"bo\"}; n.add({3, 1}); Names m{\"x\"};\n"
            "  printf(\"%lu %s %s %lu %.2f %.2f\\n\", n.all.size(), n.all[1].c_str(), n.all[2].c_str(), m.all.size(), mean({1.0, 2.0, 4.5}), mean({})); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "4 bo *** 1 2.50 0.00\n")

    def test_the_largest_of_a_list(self) -> None:
        printed = _built_and_run(
            "#include <cstdio>\n#include <algorithm>\n#include <string>\n"
            "int main() { int a = 4, b = 9, c = 2; std::string x = \"pear\", y = \"fig\";\n"
            "  printf(\"%d %d %s %d\\n\", std::max({a, b, c}), std::min({a, b, c, 7}), std::min({x, y}).c_str(), std::max(a, b)); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "9 2 fig 9\n")

    def test_a_call_given_its_room_is_not_a_thrown_away_answer(self) -> None:
        # Read as an answer no one keeps, `V r = pass(a);` - already written
        # as `pass(&r, &a)` - was handed a second room.
        printed = _built_and_run(
            "#include <cstdio>\n"
            "struct V { int x; V(int v) : x(v) {} V(const V &o) : x(o.x) {} ~V() {} };\n"
            "static V pass(V p) { p.x += 10; return p; }\n"
            "int main() { V a(1); V r = pass(a); printf(\"%d %d\\n\", r.x, a.x); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "11 1\n")

    def test_a_template_head_declares_no_object(self) -> None:
        # Read as a declaration, `template <typename T> struct X<T *>` put
        # out an object called `struct`, which <type_traits> did as well.
        printed = _built_and_run(
            "#include <cstdio>\n#include <type_traits>\n"
            "template <typename T> struct IsPointer { static const int value = 0; };\n"
            "template <typename T> struct IsPointer<T *> { static const int value = 1; };\n"
            "int main() { printf(\"%d %d\\n\", IsPointer<int>::value, IsPointer<int *>::value); return 0; }\n"
        )
        if printed is not None:
            self.assertEqual(printed, "0 1\n")


class HeaderNamesAndTheCHeadersMacros(unittest.TestCase):
    """py2bin's C++ headers are compiled after its C headers' macros."""

    def test_no_name_of_its_own_is_a_macro_of_the_c_headers(self) -> None:
        # Asked of the C headers themselves rather than written out: every
        # object-like `__` macro they define, which is what a parameter or a
        # local named the same silently becomes. `__out` is SAL's, defined
        # as nothing by <sal.h>, and the stream core took `char *__out` - so
        # on Windows the parameter had no name, and a program including
        # <iostream> was refused with "expected an expression, found ','".
        from py2bin import c_preprocessor
        from py2bin.cpp_frontend import _BUILTIN_CPP_HEADERS

        macros: "set[str]" = set()
        for value in vars(c_preprocessor).values():
            if isinstance(value, str) and "#define" in value:
                macros.update(
                    found.group(1)
                    for found in re.finditer(
                        r"^[ \t]*#[ \t]*define[ \t]+(__\w+)\b(?!\()", value, re.M
                    )
                )
        self.assertIn("__out", macros)
        for name, text in _BUILTIN_CPP_HEADERS.items():
            if callable(text):
                text = text("windows-x86_64")
            code = re.sub(r"(?m)^[ \t]*#.*$", "", text)
            code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
            with self.subTest(header=name):
                self.assertEqual(set(re.findall(r"\b__\w+\b", code)) & macros, set())


class TheTreeContainers(unittest.TestCase):
    """set, map and their multis as libc++ builds them, and walks back from the end."""

    def test_copies_of_maps_and_sets_are_their_own(self) -> None:
        'A copied map or set is its own: changing the copy leaves the original'
        printed = _built_and_run(
            '// A copied map or set is its own: changing the copy leaves the original\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <set>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::map<int, int> a; a[1] = 1;\n'
            '    std::map<int, int> b = a;\n'
            '    b[1] = 5; b[2] = 2;\n'
            '    std::set<std::string> s; s.insert("x");\n'
            '    std::set<std::string> t = s;\n'
            '    t.insert("y");\n'
            '    printf("%d %zu %d %zu | %zu %zu\\n", a[1], a.size(), b[1], b.size(), s.size(), t.size());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 1 5 2 | 1 2\n')

    def test_a_map_passed_by_value_is_a_copy(self) -> None:
        "A map passed by value is a copy the function cannot change the caller's through"
        printed = _built_and_run(
            "// A map passed by value is a copy the function cannot change the caller's through\n"
            '#include <cstdio>\n'
            '#include <map>\n'
            'void bump(std::map<int, int> m) { m[1] = 99; }\n'
            'int main() { std::map<int, int> a; a[1] = 1; bump(a); printf("%d\\n", a[1]); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1\n')

    def test_sets_maps_and_multis_through_their_interface(self) -> None:
        'set, multiset, map and multimap: insert, find, bounds, erase, reverse walks and at'
        printed = _built_and_run(
            '// set, multiset, map and multimap: insert, find, bounds, erase, reverse walks and at\n'
            '#include <cstdio>\n'
            '#include <functional>\n'
            '#include <map>\n'
            '#include <set>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'int main() {\n'
            '    std::set<int> s;\n'
            '    for (int x : {5, 1, 9, 3, 7, 3, 1}) s.insert(x);\n'
            '    auto [it, fresh] = s.insert(4);\n'
            '    auto again = s.insert(4);\n'
            '    printf("%zu %d %d %d |", s.size(), *it, (int)fresh, (int)again.second);\n'
            '    for (int x : s) printf(" %d", x);\n'
            '    printf(" | %d %d %d %d", *s.begin(), *s.rbegin(), *s.lower_bound(6), *s.upper_bound(7));\n'
            '    printf(" | %zu %zu %d\\n", s.count(3), s.count(2), (int)(s.find(8) == s.end()));\n'
            '    s.erase(3); s.erase(s.find(9));\n'
            '    for (auto i = s.begin(); i != s.end(); ) { if (*i % 2 == 0) i = s.erase(i); else ++i; }\n'
            '    for (int x : s) printf("%d ", x);\n'
            '    std::set<int, std::greater<int>> down = {4, 8, 2};\n'
            '    for (int x : down) printf("[%d]", x);\n'
            '    std::multiset<std::string> words = {"b", "a", "b", "c", "b"};\n'
            '    printf(" %zu %zu", words.size(), words.count("b"));\n'
            '    words.erase(words.find("b"));\n'
            '    printf(" %zu", words.count("b"));\n'
            '    words.erase("b");\n'
            '    printf(" %zu %s\\n", words.size(), words.begin()->c_str());\n'
            '    std::map<std::string, std::vector<int>> groups;\n'
            '    groups["odd"].push_back(1); groups["even"].push_back(2); groups["odd"].push_back(3);\n'
            '    for (auto &[name, list] : groups) printf("%s=%zu ", name.c_str(), list.size());\n'
            '    std::map<int, int> m = {{3, 30}, {1, 10}, {2, 20}};\n'
            '    m.erase(2);\n'
            '    m.insert({5, 50}); m.emplace(4, 40); m.try_emplace(4, 99); m.insert_or_assign(1, 11);\n'
            '    for (auto p = m.rbegin(); p != m.rend(); ++p) printf("(%d,%d)", p->first, p->second);\n'
            '    printf(" %d %zu\\n", m.lower_bound(2)->first, m.count(4));\n'
            '    std::multimap<int, char> mm;\n'
            "    mm.insert({2, 'b'}); mm.insert({1, 'a'}); mm.insert({2, 'c'}); mm.emplace(2, 'd');\n"
            '    auto range = mm.equal_range(2);\n'
            '    for (auto q = range.first; q != range.second; ++q) printf("%c", q->second);\n'
            '    std::map<int, int> copy = m;\n'
            '    copy[1] = 0;\n'
            '    printf(" %d %d %zu\\n", m[1], copy[1], mm.size());\n'
            '    try { m.at(42); } catch (const std::out_of_range &e) { printf("%s\\n", e.what()); }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6 4 1 0 | 1 3 4 5 7 9 | 1 9 7 9 | 1 0 1\n1 5 7 [8][4][2] 5 3 2 2 a\neven=1 odd=2 (5,50)(4,40)(3,30)(1,11) 3 1\nbcd 11 0 4\nmap::at:  key not found\n')

    def test_map_elements_built_and_destroyed_where_they_live(self) -> None:
        'A map of objects: each built in place by operator[], destroyed on erase and at the end'
        printed = _built_and_run(
            '// A map of objects: each built in place by operator[], destroyed on erase and at the end\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <string>\n'
            'struct Noisy {\n'
            '    int v;\n'
            '    Noisy() : v(0) { printf("make\\n"); }\n'
            '    Noisy(const Noisy &o) : v(o.v) { printf("copy %d\\n", v); }\n'
            '    Noisy &operator=(const Noisy &o) { v = o.v; printf("assign %d\\n", v); return *this; }\n'
            '    ~Noisy() { printf("gone %d\\n", v); }\n'
            '};\n'
            'int main() {\n'
            '    {\n'
            '        std::map<int, Noisy> m;\n'
            '        m[2].v = 20;\n'
            '        m[1].v = 10;\n'
            '        m.erase(2);\n'
            '        printf("size %zu\\n", m.size());\n'
            '    }\n'
            '    printf("done\\n");\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'make\nmake\ngone 20\nsize 1\ngone 10\ndone\n')

    def test_multiset_counts_and_erases_one(self) -> None:
        'A multiset: counted, one of several equal elements erased, walked, lower_bound'
        printed = _built_and_run(
            '// A multiset: counted, one of several equal elements erased, walked, lower_bound\n'
            '#include <iostream>\n'
            '#include <set>\n'
            'int main() {\n'
            '    std::multiset<int> m = {5, 1, 5, 3, 5};\n'
            '    std::cout << m.size() << " " << m.count(5) << " ";\n'
            '    m.erase(m.find(5));\n'
            '    std::cout << m.count(5) << " ";\n'
            '    for (int x : m) std::cout << x;\n'
            '    std::cout << " " << *m.lower_bound(4) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '5 3 2 1355 5\n')

    def test_a_map_walked_backwards_reading_keys(self) -> None:
        "A map walked backwards, reading only each element's key"
        printed = _built_and_run(
            "// A map walked backwards, reading only each element's key\n"
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <utility>\n'
            'int main() {\n'
            '    std::map<int, std::pair<int, int>> m;\n'
            '    m[10] = {1, 2};\n'
            '    m[20] = {3, 4};\n'
            '    for (auto p = m.rbegin(); p != m.rend(); ++p) printf("%d ", p->first);\n'
            '    printf("| %zu\\n", m.size());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '20 10 | 2\n')

    def test_a_list_walked_backwards_and_changed(self) -> None:
        'A list walked backwards, changed through the walk, and its base'
        printed = _built_and_run(
            '// A list walked backwards, changed through the walk, and its base\n'
            '#include <cstdio>\n'
            '#include <list>\n'
            'int main() {\n'
            '    std::list<int> l = {7, 8, 9};\n'
            '    for (auto it = l.rbegin(); it != l.rend(); ++it) { *it += 1; printf("%d ", *it); }\n'
            '    std::list<int>::reverse_iterator r = l.rbegin();\n'
            '    ++r;\n'
            '    printf("| %d %d %zu\\n", *r, *r.base(), l.size());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '10 9 8 | 9 10 3\n')

    def test_emplace_and_try_emplace(self) -> None:
        "emplace_back with constructor arguments, map emplace and try_emplace, and insert's binding"
        printed = _built_and_run(
            "// emplace_back with constructor arguments, map emplace and try_emplace, and insert's binding\n"
            '#include <iostream>\n'
            '#include <map>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'struct P { int x; std::string name; P(int a, std::string n) : x(a), name(n) {} };\n'
            'int main() {\n'
            '    std::vector<P> v; v.emplace_back(1, "a"); v.emplace_back(2, "b");\n'
            '    std::map<std::string, int> m;\n'
            '    m.emplace("k", 1); m.try_emplace("k", 9); m.try_emplace("j", 3);\n'
            '    auto [it, inserted] = m.insert({"z", 26});\n'
            '    std::cout << v[1].name << v.size() << " " << m["k"] << m["j"] << " " << it->second << inserted << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'b2 13 261\n')

    def test_an_iterator_from_a_binding_reached_through_its_arrow(self) -> None:
        'An iterator a structured binding names, reached through its arrow and printed'
        printed = _built_and_run(
            '// An iterator a structured binding names, reached through its arrow and printed\n'
            '#include <iostream>\n'
            '#include <map>\n'
            '#include <set>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::map<std::string, int> m;\n'
            '    m.emplace("k", 1);\n'
            '    m.try_emplace("k", 9);\n'
            '    auto [it, inserted] = m.insert({"z", 26});\n'
            '    std::cout << it->first << " " << it->second << " " << inserted << "\\n";\n'
            '    auto [again, fresh] = m.insert({"z", 40});\n'
            '    std::cout << again->second << fresh << " " << m.size() << "\\n";\n'
            '    std::set<int> s;\n'
            '    auto [where, added] = s.insert(7);\n'
            '    std::cout << *where << added << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'z 26 1\n260 2\n71\n')



class TheRestOfTheLibrary(unittest.TestCase):
    """bitset, string_view, numeric, tuples, emplace, placement new, builtins and casts."""

    def test_a_bitset_of_every_operation(self) -> None:
        'Bitsets: set, tested, shifted, combined, converted, and the exceptions they throw'
        printed = _built_and_run(
            '// Bitsets: set, tested, shifted, combined, converted, and the exceptions they throw\n'
            '#include <bitset>\n'
            '#include <iostream>\n'
            '#include <stdexcept>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::bitset<100> big;\n'
            '    big[99] = 1; big[70] = true; big.set(3);\n'
            '    std::cout << big.count() << " " << big.test(70) << " " << big[64] << " " << (big >> 30).count() << "\\n";\n'
            '    std::bitset<8> a("10110"), b(std::string("1111"));\n'
            '    std::cout << a << " " << b << " " << (a & b) << " " << (a | b) << " " << (a ^ b) << " " << ~a << "\\n";\n'
            '    std::cout << (a << 2) << " " << (a >> 1) << " " << a.to_ulong() << " " << (a == b) << (a != b) << "\\n";\n'
            '    a.flip(0).reset(1);\n'
            '    std::cout << a.to_string() << " " << a.to_string(\'.\', \'#\') << " " << a.any() << a.none() << a.all() << " " << a.size() << "\\n";\n'
            '    try { std::bitset<4> bad("10x1"); } catch (const std::invalid_argument &e) { std::cout << "invalid: " << e.what() << "\\n"; }\n'
            '    try { a.test(9); } catch (const std::out_of_range &e) { std::cout << "range: " << e.what() << "\\n"; }\n'
            '    try { big.to_ulong(); } catch (const std::overflow_error &e) { std::cout << "overflow: " << e.what() << "\\n"; }\n'
            '    std::bitset<70> seventy(~0ULL);\n'
            '    std::cout << seventy.count() << " " << std::bitset<12>(1234) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 1 0 2\n00010110 00001111 00000110 00011111 00011001 11101001\n01011000 00001011 22 01\n00010101 ...#.#.# 100 8\ninvalid: bitset string ctor has invalid argument\nrange: bitset test argument out of range\noverflow: __bitset<_N_words, _Size>::to_ulong overflow error\n64 010011010010\n')

    def test_bitset_errors_say_what_libcxx_says(self) -> None:
        "A bitset's overflow and out-of-range errors carry libc++'s messages"
        printed = _built_and_run(
            "// A bitset's overflow and out-of-range errors carry libc++'s messages\n"
            '#include <bitset>\n'
            '#include <iostream>\n'
            '#include <stdexcept>\n'
            'int main(){ std::bitset<100> b; b[80]=1; try { b.to_ullong(); } catch (const std::overflow_error &e) { std::cout << e.what() << "\\n"; } std::bitset<10> s; try { s.set(20); } catch (const std::out_of_range &e) { std::cout << e.what() << "\\n"; } try { s.reset(20); } catch (const std::out_of_range &e) { std::cout << e.what() << "\\n"; } try { s.flip(20); } catch (const std::out_of_range &e) { std::cout << e.what() << "\\n"; } try { std::bitset<4> x(std::string("01"), 5); } catch (const std::out_of_range &e) { std::cout << e.what() << "\\n"; } }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '__bitset<_N_words, _Size>::to_ullong overflow error\nbitset set argument out of range\nbitset reset argument out of range\nbitset flip argument out of range\nbitset string pos out of range\n')

    def test_string_view_trimmed_and_searched(self) -> None:
        'string_view: trimmed, split at =, compared, searched, shortened from both ends'
        printed = _built_and_run(
            '// string_view: trimmed, split at =, compared, searched, shortened from both ends\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <string_view>\n'
            'std::string_view trim(std::string_view s) {\n'
            '    unsigned long a = s.find_first_not_of(" \\t");\n'
            '    if (a == std::string_view::npos) return std::string_view();\n'
            '    unsigned long b = s.find_last_not_of(" \\t");\n'
            '    return s.substr(a, b - a + 1);\n'
            '}\n'
            'int main() {\n'
            '    std::string text = "  key = value  ";\n'
            '    std::string_view v = text;\n'
            '    std::string_view t = trim(v);\n'
            "    unsigned long eq = t.find('=');\n"
            '    std::string_view key = trim(t.substr(0, eq)), val = trim(t.substr(eq + 1));\n'
            '    std::cout << "[" << key << "][" << val << "] " << key.size() << " " << (key < val) << " " << (key == "key") << "\\n";\n'
            '    std::string_view p = "a/b/c.txt";\n'
            '    std::cout << p.rfind(\'/\') << " " << p.substr(p.rfind(\'/\') + 1) << " " << p.find("b/") << " " << p.find(\'z\') << "\\n";\n'
            '    p.remove_prefix(2); p.remove_suffix(4);\n'
            "    int n = 0; for (char c : p) { if (c == '/') n++; }\n"
            '    std::cout << p << " " << n << " " << p.front() << p.back() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[key][value] 3 1 1\n3 c.txt 2 18446744073709551615\nb/c 1 bc\n')

    def test_numeric_algorithms_with_and_without_an_operation(self) -> None:
        'accumulate, adjacent_difference, partial_sum, inner_product, iota, gcd and lcm'
        printed = _built_and_run(
            '// accumulate, adjacent_difference, partial_sum, inner_product, iota, gcd and lcm\n'
            '#include <cstdio>\n'
            '#include <list>\n'
            '#include <numeric>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'int main() {\n'
            '    std::vector<int> v = {3, 1, 4, 1, 5};\n'
            '    std::list<double> l = {0.5, 1.5, 2.0};\n'
            '    long long big = std::accumulate(v.begin(), v.end(), 10000000000LL);\n'
            '    double lsum = std::accumulate(l.begin(), l.end(), 0.0);\n'
            '    int prod = std::accumulate(v.begin(), v.end(), 1, [](int a, int b) { return a * b; });\n'
            '    std::vector<int> d(5), ps(5);\n'
            '    std::adjacent_difference(v.begin(), v.end(), d.begin());\n'
            '    std::partial_sum(v.begin(), v.end(), ps.begin(), [](int a, int b) { return a > b ? a : b; });\n'
            '    int dot = std::inner_product(v.begin(), v.end(), ps.begin(), 0);\n'
            "    std::vector<char> letters(4); std::iota(letters.begin(), letters.end(), 'w');\n"
            '    printf("%lld %g %d %d %d %d %d %c%c %d %d %d\\n", big, lsum, prod, d[1], d[4], ps[2], dot, letters[0], letters[3], std::gcd(84, -36), std::lcm(4, 6), std::reduce(v.begin(), v.end(), 0));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '10000000014 4 60 -2 4 4 57 wz 12 12 14\n')

    def test_tie_with_ignore_and_tuple_comparisons(self) -> None:
        'tie with ignore, tie unpacking a tuple a function answers, and tuples compared'
        printed = _built_and_run(
            '// tie with ignore, tie unpacking a tuple a function answers, and tuples compared\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            '#include <tuple>\n'
            '#include <utility>\n'
            '#include <vector>\n'
            '#include <algorithm>\n'
            'struct Row { std::string name; int age; double score; };\n'
            'std::tuple<int, std::string, double> parts() { return std::make_tuple(7, std::string("seven"), 7.5); }\n'
            'int main() {\n'
            '    std::vector<Row> rows = {{"b", 30, 1.5}, {"a", 30, 2.5}, {"c", 20, 0.5}, {"a", 25, 9.0}};\n'
            '    std::sort(rows.begin(), rows.end(), [](const Row &x, const Row &y) { return std::tie(x.age, x.name) < std::tie(y.age, y.name); });\n'
            '    for (const Row &r : rows) printf("%s%d ", r.name.c_str(), r.age);\n'
            '    int n; std::string word; double d;\n'
            '    std::tie(n, word, d) = parts();\n'
            '    int lo, hi; std::tie(lo, std::ignore) = std::make_pair(3, 4);\n'
            '    std::tie(lo, hi) = std::make_pair(5, 6);\n'
            '    std::tuple<int, int, int> a(1, 2, 3), b(1, 3, 0);\n'
            '    printf("| %d %s %g %d %d | %d %d %d %d\\n", n, word.c_str(), d, lo, hi, (int)(a < b), (int)(a == b), (int)(std::tie(lo, hi) == std::tie(lo, hi)), (int)(a >= b));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'c20 a25 a30 b30 | 7 seven 7.5 5 6 | 1 0 1 0\n')

    def test_a_variant_assigned_each_alternative(self) -> None:
        'A variant holding an int, then a string: get, index and holds_alternative'
        printed = _built_and_run(
            '// A variant holding an int, then a string: get, index and holds_alternative\n'
            '#include <iostream>\n'
            '#include <variant>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::variant<int, std::string> v = 42;\n'
            '    std::cout << std::get<int>(v) << " " << v.index() << "\\n";\n'
            '    v = std::string("hi");\n'
            '    std::cout << std::get<std::string>(v) << " " << v.index() << " " << std::holds_alternative<int>(v) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '42 0\nhi 1 0\n')

    def test_emplace_back_on_vectors_of_three_kinds(self) -> None:
        'emplace_back and emplace on vectors of objects, of ints and of strings'
        printed = _built_and_run(
            '// emplace_back and emplace on vectors of objects, of ints and of strings\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'struct P { int x; std::string name; P(int a, std::string n) : x(a), name(n) { printf("make %d\\n", a); } P(const P &o) : x(o.x), name(o.name) { printf("copy %d\\n", x); } ~P() { printf("gone %d\\n", x); } };\n'
            'int main() {\n'
            '    std::vector<P> v;\n'
            '    v.reserve(4);\n'
            '    v.emplace_back(1, "one");\n'
            '    P &two = v.emplace_back(2, "two");\n'
            '    two.x = 22;\n'
            '    std::vector<int> n;\n'
            '    n.emplace_back(5); n.emplace_back(); n.emplace(n.begin(), 9);\n'
            '    std::vector<std::string> s;\n'
            '    s.emplace_back("abc"); s.emplace_back(3, \'z\');\n'
            '    printf("%zu %d %s %d | %d %d %d | %s %s\\n", v.size(), v[1].x, v[0].name.c_str(), v[0].x, n[0], n[1], n[2], s[0].c_str(), s[1].c_str());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'make 1\nmake 2\n2 22 one 1 | 9 5 0 | abc zzz\ngone 22\ngone 1\n')

    def test_emplace_at_both_ends_of_lists_and_deques(self) -> None:
        'emplace_back and emplace_front on a list and on deques, built where they live'
        printed = _built_and_run(
            '// emplace_back and emplace_front on a list and on deques, built where they live\n'
            '#include <cstdio>\n'
            '#include <deque>\n'
            '#include <list>\n'
            '#include <string>\n'
            'struct Q { int k; Q(int a, int b) : k(a * 10 + b) { printf("built %d\\n", k); } ~Q() { printf("gone %d\\n", k); } };\n'
            'int main() {\n'
            '    std::list<Q> l;\n'
            '    l.emplace_back(1, 2); l.emplace_front(3, 4);\n'
            '    std::deque<Q> d;\n'
            '    d.emplace_back(5, 6); d.emplace_front(7, 8);\n'
            '    std::deque<std::string> ds; ds.emplace_back(2, \'q\'); ds.emplace_front("front");\n'
            '    printf("%d %d | %d %d | %s %s\\n", l.front().k, l.back().k, d.front().k, d.back().k, ds.front().c_str(), ds.back().c_str());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'built 12\nbuilt 34\nbuilt 56\nbuilt 78\n34 12 | 78 56 | front qq\ngone 78\ngone 56\ngone 34\ngone 12\n')

    def test_placement_new_of_numbers(self) -> None:
        'Placement new of an int, a double and a value-initialised int into raw storage'
        printed = _built_and_run(
            '// Placement new of an int, a double and a value-initialised int into raw storage\n'
            '#include <cstdio>\n'
            '#include <cstdlib>\n'
            '#include <new>\n'
            'int main() {\n'
            '    void *room = malloc(16);\n'
            '    int *a = new (room) int(5);\n'
            '    printf("%d\\n", *a + 1);\n'
            '    double *d = new ((char *)room + 8) double(2.5);\n'
            '    printf("%g\\n", *d);\n'
            '    int *z = new (room) int();\n'
            '    printf("%d\\n", *z);\n'
            '    free(room);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6\n2.5\n0\n')

    def test_the_bit_builtins_of_every_width(self) -> None:
        "GCC's bit builtins at every width: popcount, clz, ctz, parity, ffs, bswap, expect"
        printed = _built_and_run(
            "// GCC's bit builtins at every width: popcount, clz, ctz, parity, ffs, bswap, expect\n"
            '#include <cstdio>\n'
            'int main() {\n'
            '    unsigned long long v = 0xF0F0000000000000ULL;\n'
            '    int x = 40;\n'
            '    if (__builtin_expect(x > 3, 1)) x++;\n'
            '    printf("%d %d %d %d %d %d %d\\n", __builtin_popcountll(v), __builtin_clzll(v), __builtin_ctzll(v), __builtin_parity(7u), __builtin_ffs(x), __builtin_clz(1u), __builtin_ctz(8u));\n'
            '    printf("%x %llx %d\\n", __builtin_bswap32(0x12345678u), __builtin_bswap64(0x0102030405060708ULL), __builtin_popcountl(255ul));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '8 0 52 1 1 31 3\n78563412 807060504030201 8\n')

    def test_functional_casts_of_numbers(self) -> None:
        'Functional casts - int(3.7), double(5), long(a) - and one inside a template'
        printed = _built_and_run(
            '// Functional casts - int(3.7), double(5), long(a) - and one inside a template\n'
            '#include <cstdio>\n'
            'template<typename T> T make(double v) { T made = T(v); return made; }\n'
            'int main() {\n'
            '    int a = int(3.7);\n'
            '    double d = double(5) / 2;\n'
            '    long l = long(a) * 3;\n'
            '    unsigned char c = (unsigned char)(300);\n'
            '    printf("%d %g %ld %d %d %g\\n", a, d, l, c, make<int>(9.9), make<double>(1.5));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 2.5 9 44 9 1.5\n')

    def test_a_recursive_lambda_through_std_function(self) -> None:
        'A lambda that calls itself through the std::function it is stored in'
        printed = _built_and_run(
            '// A lambda that calls itself through the std::function it is stored in\n'
            '#include <cstdio>\n'
            '#include <functional>\n'
            'int main() {\n'
            '    std::function<int(int)> fact = [&](int n) { return n < 2 ? 1 : n * fact(n - 1); };\n'
            '    printf("%d\\n", fact(6));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '720\n')



class NamesAndTemplates(unittest.TestCase):
    """Names kept apart from std's, auto answers, variable templates, folds and unnamed parameters."""

    def test_std_swap_is_not_the_programs_swap(self) -> None:
        "std::swap is std's even where the program has a swap of its own"
        printed = _built_and_run(
            "// std::swap is std's even where the program has a swap of its own\n"
            '#include <cstdio>\n'
            '#include <map>\n'
            'void swap(int &a, int &b) { int t = a; a = b; b = t; printf("mine\\n"); }\n'
            'int main() { int x = 1, y = 2; swap(x, y); std::swap(x, y); printf("%d %d\\n", x, y); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'mine\n1 2\n')

    def test_globals_named_like_std_count_left_right_next(self) -> None:
        'Globals named count, left, right and next, beside std::count, std::left and the rest'
        printed = _built_and_run(
            '// Globals named count, left, right and next, beside std::count, std::left and the rest\n'
            '#include <cstdio>\n'
            '#include <algorithm>\n'
            '#include <iostream>\n'
            '#include <vector>\n'
            'int count = 0;\n'
            'int left = 3, right = 9;\n'
            'int next[4] = {1, 2, 3, 0};\n'
            'int main() {\n'
            '    std::vector<int> v = {3, 1, 3, 2};\n'
            '    count = (int)std::count(v.begin(), v.end(), 3);\n'
            '    std::sort(v.begin(), v.end());\n'
            '    std::cout << std::left << count << " " << left << " " << right << " " << next[2] << " " << v[0] << v[3] << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '2 3 9 3 13\n')

    def test_using_std_swap_inside_a_function(self) -> None:
        "using std::swap inside a function finds std's for strings; the program's own is for ints"
        printed = _built_and_run(
            "// using std::swap inside a function finds std's for strings; the program's own is for ints\n"
            '#include <cstdio>\n'
            '#include <vector>\n'
            '#include <string>\n'
            'void swap(int &a, int &b) { int t = a; a = b; b = t; printf("mine\\n"); }\n'
            'int main() {\n'
            '    std::string s = "one", t = "two";\n'
            '    using std::swap;\n'
            '    swap(s, t);\n'
            '    int x = 1, y = 2;\n'
            '    std::swap(x, y);\n'
            '    printf("%s %s %d %d\\n", s.c_str(), t.c_str(), x, y);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'two one 2 1\n')

    def test_a_global_after_a_function_named_like_a_namespaces(self) -> None:
        'An object the file declares after a function, named like one in a namespace'
        printed = _built_and_run(
            '// An object the file declares after a function, named like one in a namespace\n'
            '#include <iostream>\n'
            'namespace a { int count = 1; }\n'
            'void touch() { a::count = 7; }\n'
            'int count = 5;\n'
            'int main() { touch(); std::cout << count << " " << a::count << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '5 7\n')

    def test_a_programs_is_same_v_beside_stds(self) -> None:
        "A program's own is_same_v beside the library's"
        printed = _built_and_run(
            "// A program's own is_same_v beside the library's\n"
            '#include <iostream>\n'
            '#include <type_traits>\n'
            'template <class A, class B> constexpr bool is_same_v = sizeof(A) == sizeof(B);\n'
            'int main() {\n'
            '    std::cout << is_same_v<int, float> << std::is_same_v<int, float> << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '10\n')

    def test_auto_recursion_settled_by_the_first_return(self) -> None:
        'Recursive functions answering auto: the first return settles the type'
        printed = _built_and_run(
            '// Recursive functions answering auto: the first return settles the type\n'
            '#include <iostream>\n'
            'auto fact(int n) { if (n <= 1) return 1LL; return n * fact(n - 1); }\n'
            'auto fib(int n) { if (n < 2) return n; return fib(n - 1) + fib(n - 2); }\n'
            'int main() { std::cout << fact(20) << " " << fib(20) << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '2432902008176640000 6765\n')

    def test_methods_answering_auto(self) -> None:
        'Methods answering auto: a member, a reference to one, a const reference, a product, a pointer'
        printed = _built_and_run(
            '// Methods answering auto: a member, a reference to one, a const reference, a product, a pointer\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'struct Bag {\n'
            '    std::vector<int> items;\n'
            '    std::string label;\n'
            '    double scale = 1.5;\n'
            '    auto count() const { return items.size(); }\n'
            '    auto &first() { return items[0]; }\n'
            '    const auto &name() const { return label; }\n'
            '    auto scaled(int i) const { return items[i] * scale; }\n'
            '    auto data() { return items.data(); }\n'
            '};\n'
            'int main() {\n'
            '    Bag b{{4, 5, 6}, "bag"};\n'
            '    b.first() = 40;\n'
            '    std::cout << b.count() << " " << b.first() << " " << b.name() << " " << b.scaled(1) << " " << *(b.data() + 2) << "\\n";\n'
            '    auto n = b.count();\n'
            '    std::cout << n * 2 << " " << b.name().size() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 40 bag 7.5 6\n6 3\n')

    def test_auto_answers_through_templates_and_if_constexpr(self) -> None:
        "auto answers through templates, a pack, if constexpr and a class template's methods"
        printed = _built_and_run(
            "// auto answers through templates, a pack, if constexpr and a class template's methods\n"
            '#include <iostream>\n'
            '#include <type_traits>\n'
            'template <typename T> auto twice(T a) { return a + a; }\n'
            'template <typename... T> auto total(T... xs) { return (xs + ... + 0); }\n'
            'template <typename T> auto describe(T v) {\n'
            '    if constexpr (std::is_integral_v<T>) return v * 10;\n'
            '    else return v / 2;\n'
            '}\n'
            'template <typename T> struct Box {\n'
            '    T v;\n'
            '    auto get() const { return v; }\n'
            '    auto doubled() const { return twice(v); }\n'
            '};\n'
            'int main() {\n'
            '    Box<double> b{1.25};\n'
            '    std::cout << twice(3) << " " << twice(1.25) << " " << total(1, 2, 3) << " " << total(1.5, 2) << "\\n";\n'
            '    std::cout << describe(4) << " " << describe(5.0) << " " << b.get() << " " << b.doubled() << "\\n";\n'
            '    auto t = total(4, 5);\n'
            '    std::cout << t << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6 2.5 6 3.5\n40 2.5 1.25 2.5\n9\n')

    def test_type_trait_shorthands(self) -> None:
        'The trait shorthands: _v in if constexpr and printed, _t as types'
        printed = _built_and_run(
            '// The trait shorthands: _v in if constexpr and printed, _t as types\n'
            '#include <iostream>\n'
            '#include <type_traits>\n'
            '#include <string>\n'
            'template <typename T> std::string kind(T) {\n'
            '    if constexpr (std::is_same_v<T, bool>) return "bool";\n'
            '    else if constexpr (std::is_integral_v<T>) return std::is_signed_v<T> ? "signed" : "unsigned";\n'
            '    else if constexpr (std::is_floating_point_v<T>) return "floating";\n'
            '    else if constexpr (std::is_pointer_v<T>) return "pointer";\n'
            '    else return "other";\n'
            '}\n'
            'int main() {\n'
            '    int i = 0; unsigned u = 0; double d = 0; const char *p = "x";\n'
            '    std::cout << kind(i) << " " << kind(u) << " " << kind(d) << " " << kind(p) << " " << kind(true) << "\\n";\n'
            '    std::remove_reference_t<int &> a = 3;\n'
            '    std::conditional_t<true, long, short> b = 40;\n'
            '    std::decay_t<const int &> c = 5;\n'
            '    std::cout << a << " " << b << " " << c << " " << std::is_same_v<std::remove_cv_t<const int>, int> << std::is_arithmetic_v<std::string> << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'signed unsigned floating pointer bool\n3 40 5 10\n')

    def test_variable_templates_of_numbers(self) -> None:
        'A variable template with a value of another type, and one of a number'
        printed = _built_and_run(
            '// A variable template with a value of another type, and one of a number\n'
            '#include <iostream>\n'
            'template <class T> constexpr int bits_v = sizeof(T) * 8;\n'
            'template <int N> constexpr long square_v = (long)N * N;\n'
            'template <class T> constexpr T half_v = T(1) / T(2);\n'
            'int main() {\n'
            '    std::cout << bits_v<char> << " " << bits_v<long long> << " " << square_v<3 + 4> << " " << half_v<double> << half_v<int> << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '8 64 49 0.50\n')

    def test_fold_expressions_of_every_shape(self) -> None:
        'Left, right and binary folds over +, &&, ||, the comma and <<'
        printed = _built_and_run(
            '// Left, right and binary folds over +, &&, ||, the comma and <<\n'
            '#include <cstdio>\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'template <typename... T> auto total(T... xs) { return (... + xs); }\n'
            'template <typename... T> bool all_positive(T... xs) { return ((xs > 0) && ...); }\n'
            'template <typename... T> bool any_zero(T... xs) { return (... || (xs == 0)); }\n'
            'template <typename... T> int count_args(const T &...xs) { return (0 + ... + (xs, 1)); }\n'
            'template <typename... T> void show(const T &...xs) { (std::cout << ... << xs) << "\\n"; }\n'
            'template <typename... T> long minus_left(T... xs) { return (1000 - ... - xs); }\n'
            'int main() {\n'
            '    std::cout << total(1, 2, 3) << " " << total(1.5, 2.5) << " " << all_positive(1, 2, 3) << all_positive(1, -2) << " " << any_zero(3, 0, 1) << any_zero(1) << "\\n";\n'
            '    std::cout << count_args(1, "a", 2.0, \'c\') << " " << minus_left(10, 20, 30) << "\\n";\n'
            '    show(1, " and ", 2.5, std::string(" and "), \'z\');\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6 4 10 10\n4 940\n1 and 2.5 and z\n')

    def test_stream_chains_in_parentheses(self) -> None:
        'A stream chain in parentheses, continued after them'
        printed = _built_and_run(
            '// A stream chain in parentheses, continued after them\n'
            '#include <iostream>\n'
            'int main() {\n'
            '    int a = 1; double b = 2.5;\n'
            '    (std::cout << a << " " << b) << "\\n";\n'
            '    ((std::cout << a) << b) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 2.5\n12.5\n')

    def test_template_parameters_without_names(self) -> None:
        'A function template whose parameter has no name'
        printed = _built_and_run(
            '// A function template whose parameter has no name\n'
            '#include <iostream>\n'
            'template <typename T> int size_of(T) { return sizeof(T); }\n'
            'template <typename T, typename U> int both(T, U u) { return sizeof(T) + u; }\n'
            'int main() { std::cout << size_of(1.5) << " " << size_of(\'c\') << " " << both(1, 2) << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '8 1 6\n')

    def test_an_operator_template_for_each_box(self) -> None:
        'An operator<< template for each copy of Box<T>'
        printed = _built_and_run(
            '// An operator<< template for each copy of Box<T>\n'
            '#include <iostream>\n'
            'template<typename T>\n'
            'struct Box { T v; };\n'
            'template<typename T>\n'
            'std::ostream &operator<<(std::ostream &os, const Box<T> &b) { os << "[" << b.v << "]"; return os; }\n'
            'int main() { Box<int> a{7}; Box<double> b{2.5}; std::cout << a << " " << b << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[7] [2.5]\n')



class BracesAndWhatTheyLeaveOut(unittest.TestCase):
    """Members a brace list leaves out, statics and template-typed members; true kept a bool; types read off what a method answers."""

    def test_members_left_out_of_a_list_keep_their_values(self) -> None:
        'A member left out of a brace list takes the value its class gives it'
        printed = _built_and_run(
            '// A member left out of a brace list takes the value its class gives it\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'struct S { std::string s; int n = 5; double d = 2.5; int z; };\n'
            'int main() {\n'
            '    S x{"a"};\n'
            '    std::cout << x.s << " " << x.n << " " << x.d << " " << x.z << "\\n";\n'
            '    S y{"b", 9};\n'
            '    std::cout << y.s << " " << y.n << " " << y.d << " " << y.z << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a 5 2.5 0\nb 9 2.5 0\n')

    def test_a_struct_of_numbers_with_values_of_its_own(self) -> None:
        'Numbers only: a member left out of the list keeps the value it was declared with'
        printed = _built_and_run(
            '// Numbers only: a member left out of the list keeps the value it was declared with\n'
            '#include <iostream>\n'
            'struct P { int a; int b = 5; double c = 1.5; int d; };\n'
            'int main() {\n'
            '    P p{1};\n'
            '    P q{1, 2, 3.5};\n'
            '    P r = {7, 8};\n'
            '    std::cout << p.a << p.b << " " << p.c << " " << p.d << " | " << q.a << q.b << " " << q.c << q.d << " | " << r.a << r.b << r.c << r.d << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '15 1.5 0 | 12 3.50 | 781.50\n')

    def test_empty_braces_keep_values_of_its_own(self) -> None:
        'A struct of numbers with values of its own, declared without a list'
        printed = _built_and_run(
            '// A struct of numbers with values of its own, declared without a list\n'
            '#include <iostream>\n'
            'struct P { int a; int b = 5; double c = 1.5; int d; };\n'
            'int main() {\n'
            '    P e;\n'
            '    e.a = 0; e.d = 0;\n'
            '    std::cout << e.b << " " << e.c << "\\n";\n'
            '    P f{};\n'
            '    std::cout << f.a << f.b << " " << f.c << f.d << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '5 1.5\n05 1.50\n')

    def test_statics_take_no_place_in_a_brace_list(self) -> None:
        'Statics of every kind beside members a brace list fills'
        printed = _built_and_run(
            '// Statics of every kind beside members a brace list fills\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'struct S {\n'
            '    static int count;\n'
            '    static const int limit = 9;\n'
            '    int a;\n'
            '    std::string b;\n'
            '    static std::string tag;\n'
            '};\n'
            'int S::count = 42;\n'
            'std::string S::tag = "T";\n'
            'int main() {\n'
            '    S s{3, "x"};\n'
            '    std::cout << s.a << " " << s.b << " " << S::count << S::limit << S::tag << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 x 429T\n')

    def test_an_aggregate_whose_first_member_is_a_vector(self) -> None:
        'An aggregate whose first member is a vector, built from braces'
        printed = _built_and_run(
            '// An aggregate whose first member is a vector, built from braces\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'struct Bag {\n'
            '    std::vector<int> items;\n'
            '    std::string label;\n'
            '    int weight = 3;\n'
            '};\n'
            'int main() {\n'
            '    Bag b{{4, 5, 6}, "bag"};\n'
            '    std::cout << b.items.size() << " " << b.label << " " << b.weight << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 bag 3\n')

    def test_aggregates_given_fewer_values_than_members(self) -> None:
        'An aggregate of a vector and two strings given fewer values than members'
        printed = _built_and_run(
            '// An aggregate of a vector and two strings given fewer values than members\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'struct Rec {\n'
            '    std::vector<int> v;\n'
            '    std::string a;\n'
            '    std::string b;\n'
            '};\n'
            'struct Two {\n'
            '    std::string name;\n'
            '    std::vector<std::string> tags;\n'
            '    int n = 7;\n'
            '};\n'
            'int main() {\n'
            '    Rec r{{1, 2}, "x"};\n'
            '    std::cout << r.v.size() << " [" << r.a << "] [" << r.b << "]\\n";\n'
            '    Two t{"t"};\n'
            '    std::cout << t.name << " " << t.tags.size() << " " << t.n << "\\n";\n'
            '    Two u{"u", {"p", "q"}};\n'
            '    std::cout << u.name << " " << u.tags.size() << u.tags[1] << " " << u.n << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '2 [x] []\nt 0 7\nu 2q 7\n')

    def test_an_overload_chosen_by_a_bool_literal(self) -> None:
        'An overload chosen by a bool literal'
        printed = _built_and_run(
            '// An overload chosen by a bool literal\n'
            '#include <iostream>\n'
            'void show(int) { std::cout << "int "; }\n'
            'void show(bool) { std::cout << "bool "; }\n'
            'int main() { show(true); show(1); bool b = false; show(b); std::cout << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'bool int bool \n')

    def test_true_and_false_keep_their_type(self) -> None:
        'true and false keep their type: an overload, auto, make_pair, printf and a list'
        printed = _built_and_run(
            '// true and false keep their type: an overload, auto, make_pair, printf and a list\n'
            '#include <cstdio>\n'
            '#include <iostream>\n'
            '#include <utility>\n'
            '#include <vector>\n'
            'void show(int) { std::cout << "int "; }\n'
            'void show(bool) { std::cout << "bool "; }\n'
            'auto yes() { return true; }\n'
            'int main() {\n'
            '    show(true); show(1); show(false);\n'
            '    auto b = true;\n'
            '    show(b); show(yes());\n'
            '    auto p = std::make_pair(true, 2);\n'
            '    std::cout << sizeof(p.first) << sizeof(b) << " ";\n'
            '    printf("%d %d ", true, false);\n'
            '    std::vector<bool> v = {true, false, true};\n'
            '    int on = 0; for (bool x : v) on += x;\n'
            '    std::cout << on << "\\n";\n'
            '    if constexpr (true) std::cout << "always\\n";\n'
            '    while (true) { break; }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'bool int bool bool bool 11 1 0 2\nalways\n')

    def test_a_template_called_with_true_is_copied_for_bool(self) -> None:
        'A template called with true and false is copied for bool'
        printed = _built_and_run(
            '// A template called with true and false is copied for bool\n'
            '#include <cstdio>\n'
            'template <typename T> int width(T) { return (int)sizeof(T); }\n'
            'template <typename T> void show(T v) { printf("%d ", (int)v); }\n'
            'int main() {\n'
            '    bool flag = false;\n'
            '    printf("%d %d %d %d\\n", width(true), width(false), width(flag), width(1));\n'
            '    show(true); show(2.5); printf("\\n");\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 1 1 4\n1 2 \n')

    def test_a_member_of_what_a_method_answers_printed(self) -> None:
        'A member of what a method answers, by value and through a pointer, printed'
        printed = _built_and_run(
            '// A member of what a method answers, by value and through a pointer, printed\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'struct Point { double x; double y; };\n'
            'struct Shape {\n'
            '    Point corner;\n'
            '    std::string label;\n'
            '    Point at() const { return corner; }\n'
            '    const Point *where() const { return &corner; }\n'
            '    const std::string &name() const { return label; }\n'
            '};\n'
            'int main() {\n'
            '    Shape s{{1.5, 2.25}, "box"};\n'
            '    std::cout << s.at().x << " " << s.where()->y << " " << s.name()[1] << "\\n";\n'
            '    std::cout << s.at().x + s.where()->y << " " << s.name().size() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1.5 2.25 o\n3.75 3\n')

    def test_a_sign_in_front_of_every_width(self) -> None:
        "Unary minus and plus on numbers of every width and on a method's answer"
        printed = _built_and_run(
            "// Unary minus and plus on numbers of every width and on a method's answer\n"
            '#include <iostream>\n'
            'struct Box {\n'
            '    int w;\n'
            '    int width() const { return w; }\n'
            '    unsigned short tag() const { return 65535; }\n'
            '};\n'
            'int main() {\n'
            '    unsigned char uc = 200; short sh = -7; unsigned u = 5; long long ll = 1LL << 40;\n'
            "    float f = 1.5f; double d = 2.25; bool b = true; char c = 'A';\n"
            '    std::cout << -uc << " " << +uc << " " << -sh << " " << -u << " " << -ll << "\\n";\n'
            '    std::cout << -f << " " << +d << " " << -b << " " << +c << " " << -c << "\\n";\n'
            '    unsigned long long big = 3;\n'
            '    std::cout << -big << " " << sizeof(-uc) << sizeof(+c) << "\\n";\n'
            '    Box box{7};\n'
            '    std::cout << (box.width() > 3) << " " << box.width() % 4 << " " << -box.width() << " " << -box.tag() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '-200 200 7 4294967291 -1099511627776\n-1.5 2.25 -1 65 -65\n18446744073709551613 44\n1 3 -7 -65535\n')

    def test_assignments_whose_right_side_grows_the_left(self) -> None:
        'Assignments whose right side grows the container the left side indexes'
        printed = _built_and_run(
            '// Assignments whose right side grows the container the left side indexes\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'std::map<int, long long> memo;\n'
            'std::vector<int> grow;\n'
            'int add(int n) { for (int i = 0; i < n; i++) grow.push_back(i); return n; }\n'
            'long long fib(int n) {\n'
            '    if (n < 2) return n;\n'
            '    auto it = memo.find(n); if (it != memo.end()) return it->second;\n'
            '    return memo[n] = fib(n - 1) + fib(n - 2);\n'
            '}\n'
            'int main() {\n'
            '    std::map<std::string, int> counts;\n'
            '    counts["a"] += (int)fib(10);\n'
            '    grow.push_back(7);\n'
            '    grow[0] += add(50);\n'
            '    int x = 3, y = 4;\n'
            '    x = y + 1;\n'
            '    std::vector<int> v(3);\n'
            '    v[1] = x * 2;\n'
            '    printf("%lld %zu %d %d %d %zu %d\\n", fib(60), memo.size(), counts["a"], grow[0], v[1], grow.size(), x);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1548008755920 59 55 57 10 51 5\n')


class EachUnitStartsClean(unittest.TestCase):
    """What one translation unit made is not there for the next."""

    def test_a_second_unit_has_none_of_the_firsts_copies(self) -> None:
        # The copies of templates were kept across units: a second program
        # translated in the same process had `operator<<` written for a
        # `bitset__8` only the first had made, and its C did not declare one.
        first = with_headers(
            "#include <bitset>\n#include <iostream>\n"
            "int main() { std::bitset<8> b(5); std::cout << b << '\\n'; return 0; }\n"
        )
        self.assertTrue("bitset__8" in first, "the first unit made no copy")
        second = with_headers(
            "#include <bitset>\n#include <iostream>\n"
            "int main() { std::bitset<4> b(5); std::cout << b << '\\n'; return 0; }\n"
        )
        self.assertTrue("bitset__4" in second, "the second unit made no copy")
        self.assertFalse("bitset__8" in second, "the first unit's copy is in the second")


class StaticsKeepTheirWords(unittest.TestCase):
    """A declaration given braces keeps its static and its const: one object for every call, a const a header's pointer binds to."""

    def test_a_static_aggregate_counts_across_calls(self) -> None:
        'A local static written with braces is one object for every call: its count goes on'
        printed = _built_and_run(
            '// A local static written with braces is one object for every call: its count goes on\n'
            '#include <cstdio>\n'
            'struct C { int n; };\n'
            'int next_one() { static C c = {0}; return ++c.n; }\n'
            'int next_two() { static C c{10}; return ++c.n; }\n'
            'int main() { next_one(); next_one(); next_two(); printf("%d %d\\n", next_one(), next_two()); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 12\n')

    def test_a_static_built_by_its_constructor_from_braces(self) -> None:
        '`static Counter c{5};` runs the constructor once, on the first call'
        printed = _built_and_run(
            '// `static Counter c{5};` runs the constructor once, on the first call\n'
            '#include <cstdio>\n'
            'struct Counter { int n; Counter(int s) : n(s) {} int up() { return ++n; } };\n'
            'int next_one() { static Counter c{5}; return c.up(); }\n'
            'int main() { next_one(); next_one(); printf("%d\\n", next_one()); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '8\n')

    def test_a_static_built_member_by_member_once(self) -> None:
        'A static whose list is written member by member is written once, not on every call'
        printed = _built_and_run(
            '// A static whose list is written member by member is written once, not on every call\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'struct S { std::string name; int n; };\n'
            'std::string record(int i) {\n'
            '    static S s{"a", 0};\n'
            '    s.n += i;\n'
            '    s.name += std::to_string(i);\n'
            '    return s.name + ":" + std::to_string(s.n);\n'
            '}\n'
            'int main() { record(1); record(2); printf("%s\\n", record(3).c_str()); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a123:6\n')

    def test_a_static_with_a_string_member_keeps_it(self) -> None:
        'A local static with a string member, given a list: built on the first call and kept'
        printed = _built_and_run(
            '// A local static with a string member, given a list: built on the first call and kept\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'struct S { std::string name; int n; };\n'
            'int bump() { static S s = {"x", 1}; s.n += 1; s.name += "y"; return s.n * 100 + (int)s.name.size(); }\n'
            'int main() { bump(); bump(); printf("%d\\n", bump()); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '404\n')

    def test_a_static_with_nested_braces(self) -> None:
        'A static with a list inside its list, in a function and outside one'
        printed = _built_and_run(
            '// A static with a list inside its list, in a function and outside one\n'
            '#include <cstdio>\n'
            'struct In { int a, b; };\n'
            'struct Out { int x; In in; };\n'
            'int tick() { static Out o = {1, {2, 3}}; o.in.b += 1; return o.in.b; }\n'
            'static const Out kept = {7, {8, 9}};\n'
            'int main() { tick(); tick(); printf("%d %d %d\\n", tick(), kept.in.b, kept.x); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6 9 7\n')

    def test_const_aggregates_keep_their_const(self) -> None:
        'Const aggregates from braces: locals, file-scope ones, arrays, through const methods and references'
        printed = _built_and_run(
            '// Const aggregates from braces: locals, file-scope ones, arrays, through const methods and references\n'
            '#include <cstdio>\n'
            'struct P { int a, b; int sum() const { return a + b; } };\n'
            'struct Q { int x; P p; };\n'
            'static int total(const P &p) { return p.a * 10 + p.b; }\n'
            'const P file_p{3, 4};\n'
            'const P file_qp{5, 6};\n'
            'const P table[2] = {{1, 2}, {7, 8}};\n'
            'int main() {\n'
            '    const P p{1, 2};\n'
            '    const Q q{9, {2, 3}};\n'
            '    volatile int v{4};\n'
            '    const int xs[3]{1, 2, 3};\n'
            '    printf("%d %d %d %d\\n", p.sum(), total(p), q.p.sum(), total(q.p));\n'
            '    printf("%d %d %d %d\\n", file_p.sum(), total(file_qp), table[1].sum(), (int)v + xs[2]);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 12 5 23\n7 56 15 7\n')

    def test_static_arrays_and_pointers_from_braces(self) -> None:
        'Static arrays from braces keep their storage: a table of names and a running sum'
        printed = _built_and_run(
            '// Static arrays from braces keep their storage: a table of names and a running sum\n'
            '#include <cstdio>\n'
            'const char *at(int i) { static const char *names[2]{"zero", "one"}; return names[i]; }\n'
            'int sum() { static int xs[3]{1, 2, 3}; xs[0] += 10; return xs[0] + xs[1] + xs[2]; }\n'
            'int main() {\n'
            '    sum();\n'
            '    int second = sum();\n'
            '    int third = sum();\n'
            '    printf("%s %d %d\\n", at(1), second, third);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'one 26 36\n')

    def test_one_built_a_member_at_a_time_outside_a_function_is_refused(self) -> None:
        # Built from statements, and outside every function there is nowhere
        # for a statement to go. It reached the C stage as one, and was
        # reported there as a type name it could not find.
        with self.assertRaisesRegex(CppTranslationError, "`kept` is a S built from a list outside any function"):
            with_headers(
                "#include <string>\n"
                "struct S { std::string name; int n; };\n"
                "static S kept = {\"ab\", 4};\n"
                "int main() { return kept.n; }\n"
            )


class FunctionTypesAreNotCasts(unittest.TestCase):
    """A pointer to a function is a type: a cast to one, and a parameter that points at one, are not the cast `int(x)`."""

    def test_function_pointer_types_are_not_casts(self) -> None:
        '`long (*)(void *, int)` and `int (**slot)(int)` are types, not casts - and `double(*it)` still is one'
        printed = _built_and_run(
            '// `long (*)(void *, int)` and `int (**slot)(int)` are types, not casts - and `double(*it)` still is one\n'
            '#include <cstdio>\n'
            'static long add(void *, int n) { return n + 1; }\n'
            'static int twice(int n) { return n * 2; }\n'
            'static void install(int (**slot)(int), int (*with)(int)) { *slot = with; }\n'
            'int main() {\n'
            '    void *table[2] = {(void *)add, (void *)twice};\n'
            '    long (*first)(void *, int) = (long (*)(void *, int))table[0];\n'
            '    int (*second)(int) = (int (*)(int))table[1];\n'
            '    int (*slot)(int) = 0;\n'
            '    install(&slot, second);\n'
            '    int values[3] = {3, 4, 5};\n'
            '    int *it = values + 1;\n'
            '    double half = double(*it) / 8;\n'
            '    long widened = long(*(it + 1)) * 3;\n'
            '    printf("%ld %d %d %.2f %ld\\n", first(0, 41), second(5), slot(10), half, widened);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '42 10 20 0.50 15\n')

    def test_a_parameter_pointing_at_a_function_pointer_is_left_as_written(self) -> None:
        # OpenSSL's `EVP_PKEY_meth_get_init` takes `int (**pinit)(EVP_PKEY_CTX
        # *ctx)`. With one star allowed for, the declarator was read as a
        # cast and written `((int)(**pinit))` in the middle of the list.
        out = translate(
            "struct Ctx { int n; };\n"
            "extern \"C\" void get_init(const int *m, int (**pinit)(struct Ctx *ctx));\n"
            "int main() { return 0; }\n",
            "p.cpp",
        )
        self.assertIn("int (**pinit)(struct Ctx *ctx)", out)
        self.assertNotIn("((int)(", out)


class ReadFromTheScopesAround(unittest.TestCase):
    """A key, an overload and a string's source read from the scopes around a block: erase by key through a shared_ptr, a map indexed by a char-pointer element."""

    def test_a_key_declared_outside_the_block_chooses_erase(self) -> None:
        "SidecarBridge's shape: the key is declared by the loop around the block that erases it"
        printed = _built_and_run(
            "// SidecarBridge's shape: the key is declared by the loop around the block that erases it\n"
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <memory>\n'
            '#include <string>\n'
            'std::string jsonString(const std::string &a, const char *k) { return a + k; }\n'
            'class Transport {\n'
            'public:\n'
            '    struct Session { struct TransferState { long expectedSize = 0; long offset = 0; }; std::map<std::string, TransferState> transfers; bool closed = false; };\n'
            '    void handle();\n'
            '};\n'
            'void Transport::handle() {\n'
            '    auto session = std::make_shared<Session>();\n'
            '    auto closeSession = [&] { session->closed = true; };\n'
            '    session->transfers["xa"].expectedSize = 0;\n'
            '    session->transfers["xb"].expectedSize = 4;\n'
            '    std::string all[3] = {"x", "x", "y"};\n'
            '    std::string kinds[3] = {"complete", "other", "complete"};\n'
            '    int n = 0;\n'
            '    while (n < 3) {\n'
            '        const std::string transfer = all[n];\n'
            '        const std::string kind = kinds[n];\n'
            '        n++;\n'
            '        const std::string transferID = jsonString(transfer, "a");\n'
            '        if (kind == "other") {\n'
            '            continue;\n'
            '        } else if (kind == "complete") {\n'
            '            auto found = session->transfers.find(transferID);\n'
            '            if (found == session->transfers.end() || found->second.offset != found->second.expectedSize) {\n'
            '                continue;\n'
            '            }\n'
            '            const long completedSize = found->second.expectedSize;\n'
            '            const std::string digest = jsonString(transfer, "sha256");\n'
            '            session->transfers.erase(transferID);\n'
            '            printf("%ld %s\\n", completedSize, digest.c_str());\n'
            '        }\n'
            '    }\n'
            '    closeSession();\n'
            '    printf("%d %d\\n", (int)session->transfers.size(), (int)session->closed);\n'
            '}\n'
            'int main() { Transport t; t.handle(); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '0 xsha256\n1 1\n')

    def test_a_map_erased_by_key_through_a_shared_ptr(self) -> None:
        '`session->transfers.erase(id)` through a shared_ptr, after a find, inside a loop with continue'
        printed = _built_and_run(
            '// `session->transfers.erase(id)` through a shared_ptr, after a find, inside a loop with continue\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <memory>\n'
            '#include <string>\n'
            'struct T { long size = 0; long at = 0; };\n'
            'struct Session { std::map<std::string, T> transfers; };\n'
            'int main() {\n'
            '    auto session = std::make_shared<Session>();\n'
            '    session->transfers["a"].size = 3;\n'
            '    session->transfers["b"].size = 4;\n'
            '    std::string ids[2] = {"a", "c"};\n'
            '    for (int i = 0; i < 2; i++) {\n'
            '        const std::string id = ids[i];\n'
            '        auto found = session->transfers.find(id);\n'
            '        if (found == session->transfers.end() || found->second.at != 0) {\n'
            '            continue;\n'
            '        }\n'
            '        const long done = found->second.size;\n'
            '        session->transfers.erase(id);\n'
            '        printf("%ld %d\\n", done, (int)session->transfers.size());\n'
            '    }\n'
            '    size_t gone = session->transfers.erase(std::string("b"));\n'
            '    printf("%d %d\\n", (int)gone, (int)session->transfers.size());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3 1\n1 0\n')

    def test_a_map_indexed_by_a_char_pointer_element(self) -> None:
        'a map indexed by an element of a char-pointer array, in a loop the array is declared outside of'
        printed = _built_and_run(
            '// a map indexed by an element of a char-pointer array, in a loop the array is declared outside of\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::map<std::string, int> m;\n'
            '    const char *names[2] = {"a", "b"};\n'
            '    for (int i = 0; i < 2; i++) m[names[i]] = i + 1;\n'
            '    printf("%d %d\\n", m["a"], m["b"]);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 2\n')

    def test_a_map_indexed_by_a_pointer_and_an_element(self) -> None:
        'a map indexed by a char-pointer variable and by an element - both build a string'
        printed = _built_and_run(
            '// a map indexed by a char-pointer variable and by an element - both build a string\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <string>\n'
            'int main() {\n'
            '    std::map<std::string, int> m;\n'
            '    const char *one = "a";\n'
            '    m[one] = 5;\n'
            '    const char *names[2] = {"a", "b"};\n'
            '    m[names[1]] = 7;\n'
            '    printf("%d %d\\n", m["a"], m["b"]);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '5 7\n')

    def test_a_shared_ptr_parameter_erases_by_key(self) -> None:
        'erase by key through a shared_ptr parameter, in a member function, after a find'
        printed = _built_and_run(
            '// erase by key through a shared_ptr parameter, in a member function, after a find\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <memory>\n'
            '#include <string>\n'
            'struct Session { struct TransferState { long expectedSize = 0; long offset = 0; }; std::map<std::string, TransferState> transfers; };\n'
            'std::string jsonString(const std::string &a, const char *) { return a + "!"; }\n'
            'class Transport {\n'
            'public:\n'
            '    void loop(std::shared_ptr<Session> session) {\n'
            '        std::string ids[2] = {"a", "c"};\n'
            '        for (int i = 0; i < 2; i++) {\n'
            '            const std::string transferID = ids[i];\n'
            '            auto found = session->transfers.find(transferID);\n'
            '            if (found == session->transfers.end() || found->second.offset != found->second.expectedSize) {\n'
            '                continue;\n'
            '            }\n'
            '            const long completedSize = found->second.expectedSize;\n'
            '            const std::string digest = jsonString(transferID, "sha256");\n'
            '            session->transfers.erase(transferID);\n'
            '            printf("%ld %s %d\\n", completedSize, digest.c_str(), (int)session->transfers.size());\n'
            '        }\n'
            '    }\n'
            '};\n'
            'int main() {\n'
            '    auto session = std::make_shared<Session>();\n'
            '    session->transfers["a"].expectedSize = 0;\n'
            '    session->transfers["b"].expectedSize = 4;\n'
            '    Transport t;\n'
            '    t.loop(session);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '0 a! 1\n')

    def test_a_shared_ptrs_map_indexed_by_an_element(self) -> None:
        'the same through a shared_ptr: s->m[names[i]] builds the key string the map wants'
        printed = _built_and_run(
            '// the same through a shared_ptr: s->m[names[i]] builds the key string the map wants\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <memory>\n'
            '#include <string>\n'
            'struct S { std::map<std::string, int> m; };\n'
            'int main() {\n'
            '    auto s = std::make_shared<S>();\n'
            '    const char *names[2] = {"a", "b"};\n'
            '    for (int i = 0; i < 2; i++) s->m[names[i]] = i + 1;\n'
            '    printf("%d %d\\n", s->m["a"], s->m["b"]);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 2\n')

    def test_a_string_from_an_element_in_a_methods_block(self) -> None:
        'in a method, a block builds a string from an element of a char-pointer array the method declared'
        printed = _built_and_run(
            '// in a method, a block builds a string from an element of a char-pointer array the method declared\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'class Box { public: void run(); };\n'
            'void Box::run() {\n'
            '    const char *kinds[2] = {"one", "two"};\n'
            '    int n = 0;\n'
            '    {\n'
            '        const std::string kind = kinds[n];\n'
            '        n++;\n'
            '        printf("%s\\n", kind.c_str());\n'
            '    }\n'
            '}\n'
            'int main() { Box b; b.run(); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'one\n')

    def test_erase_reached_every_way(self) -> None:
        "A map's erase by key and by iterator, reached through a shared_ptr, a raw pointer and the object itself"
        printed = _built_and_run(
            "// A map's erase by key and by iterator, reached through a shared_ptr, a raw pointer and the object itself\n"
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <memory>\n'
            '#include <string>\n'
            'struct T { long size = 0; };\n'
            'struct Session { std::map<std::string, T> transfers; };\n'
            'int main() {\n'
            '    auto session = std::make_shared<Session>();\n'
            '    Session plain;\n'
            '    Session *p = &plain;\n'
            '    const char *names[4] = {"a", "b", "c", "d"};\n'
            '    for (int i = 0; i < 4; i++) {\n'
            '        session->transfers[names[i]].size = i;\n'
            '        plain.transfers[names[i]].size = i * 10;\n'
            '    }\n'
            '    const std::string a = "a";\n'
            '    std::string b = "b";\n'
            '    size_t first = session->transfers.erase(a);\n'
            '    session->transfers.erase(b);\n'
            '    session->transfers.erase(std::string("zz"));\n'
            '    auto it = session->transfers.find("c");\n'
            '    auto next = session->transfers.erase(it);\n'
            '    p->transfers.erase(a);\n'
            '    plain.transfers.erase(std::string("d"));\n'
            '    printf("%d %d %s\\n", (int)first, (int)session->transfers.size(), next->first.c_str());\n'
            '    printf("%d %ld\\n", (int)plain.transfers.size(), plain.transfers.begin()->second.size);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 1 d\n2 10\n')

    def test_strings_built_from_char_pointers_that_are_not_literals(self) -> None:
        'strings built from char pointers that are not literals: a variable, an element, a member, three spellings'
        printed = _built_and_run(
            '// strings built from char pointers that are not literals: a variable, an element, a member, three spellings\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'struct Named { const char *name; };\n'
            'int main() {\n'
            '    const char *kinds[3] = {"complete", "other", "begin"};\n'
            '    const char *one = "plain";\n'
            '    Named n{"member"};\n'
            '    const std::string a = kinds[1];\n'
            '    std::string b = one;\n'
            '    std::string c = n.name;\n'
            '    std::string d(kinds[2]);\n'
            '    std::string e{kinds[0]};\n'
            '    printf("%s %s %s %s %s %d\\n", a.c_str(), b.c_str(), c.c_str(), d.c_str(), e.c_str(), (int)(a.size() + e.size()));\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'other plain member begin complete 13\n')


class GapsFilledIn(unittest.TestCase):
    """What was refused and is not: a file-scope aggregate with a method, a template argument worked out, a variable template assigned, a literal's suffix as its type, a vector from a range of anything."""

    def test_a_vector_built_from_a_range_of_anything(self) -> None:
        "A vector built from a range: char pointers into strings, a set's iterators, an array, another vector, ints into doubles"
        printed = _built_and_run(
            "// A vector built from a range: char pointers into strings, a set's iterators, an array, another vector, ints into doubles\n"
            '#include <iostream>\n'
            '#include <set>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'int main() {\n'
            '    const char *raw[3] = {"one", "two", "three"};\n'
            '    std::vector<std::string> words(raw, raw + 3);\n'
            '    std::set<int> s = {5, 1, 3};\n'
            '    std::vector<int> sorted(s.begin(), s.end());\n'
            '    int xs[4] = {4, 3, 2, 1};\n'
            '    std::vector<int> copy(xs, xs + 4);\n'
            '    std::vector<double> widened(copy.begin(), copy.end());\n'
            '    std::vector<std::string> again(words.begin() + 1, words.end());\n'
            '    for (const auto &w : words) std::cout << w << " ";\n'
            '    for (int v : sorted) std::cout << v << " ";\n'
            '    for (double d : widened) std::cout << d / 2 << " ";\n'
            '    for (const auto &w : again) std::cout << w << " ";\n'
            '    std::cout << words.size() + sorted.size() + again.size() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'one two three 1 3 5 2 1.5 1 0.5 two three 8\n')

    def test_file_scope_aggregates_with_methods(self) -> None:
        'File-scope aggregates from brace lists, on structs that have methods: const, static, nested, an array'
        printed = _built_and_run(
            '// File-scope aggregates from brace lists, on structs that have methods: const, static, nested, an array\n'
            '#include <cstdio>\n'
            'struct P { int a, b; int sum() const { return a + b; } };\n'
            'struct Q { int x; P p; int total() const { return x + p.sum(); } };\n'
            'const Q file_q = {1, {5, 6}};\n'
            'static Q counted = {2, {3, 4}};\n'
            'const P file_p{3, 4};\n'
            'Q plain{7, {8, 9}};\n'
            'const P table[2] = {{1, 2}, {7, 8}};\n'
            'int main() {\n'
            '    counted.x += 10;\n'
            '    printf("%d %d %d %d %d\\n", file_q.total(), counted.total(), file_p.sum(), plain.total(), table[1].sum());\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '12 19 7 24 15\n')

    def test_literal_suffixes_choose_their_type(self) -> None:
        '`10L` is a long and `10LL` a long long: each chooses its own overload and its own template copy'
        printed = _built_and_run(
            '// `10L` is a long and `10LL` a long long: each chooses its own overload and its own template copy\n'
            '#include <cstdio>\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'const char *kind(int) { return "int"; }\n'
            'const char *kind(long) { return "long"; }\n'
            'const char *kind(long long) { return "long long"; }\n'
            'const char *kind(unsigned) { return "unsigned"; }\n'
            'const char *kind(unsigned long) { return "unsigned long"; }\n'
            'const char *kind(unsigned long long) { return "unsigned long long"; }\n'
            'template <class T> int calls = 0;\n'
            'template <class T> T twice(T v) { calls<T>++; return v + v; }\n'
            'int main() {\n'
            '    printf("%s %s %s %s %s %s\\n", kind(1), kind(1L), kind(1LL), kind(1u), kind(1UL), kind(1ull));\n'
            '    printf("%s %s %s\\n", kind(0x10L), kind(0x10LL), kind(0b11uL));\n'
            '    twice(1); twice(2L); twice(3L); twice(4LL);\n'
            '    printf("%d %d %d\\n", calls<int>, calls<long>, calls<long long>);\n'
            '    auto a = 7L; auto b = 7LL;\n'
            '    std::cout << a + b << " " << std::to_string(5L) << " " << std::to_string(6LL) << " " << sizeof(twice(1L)) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'int long long long unsigned unsigned long unsigned long long\nlong long long unsigned long\n1 2 1\n14 5 6 8\n')

    def test_template_arguments_worked_out(self) -> None:
        'template arguments worked out from an expression: a comparison in parentheses, sizeof, arithmetic'
        printed = _built_and_run(
            '// template arguments worked out from an expression: a comparison in parentheses, sizeof, arithmetic\n'
            '#include <cstdio>\n'
            '#include <type_traits>\n'
            'template <bool B> struct Pick { static const int value = 1; };\n'
            'template <> struct Pick<false> { static const int value = 2; };\n'
            'template <int N> struct Size { int data[N]; };\n'
            'int main() {\n'
            '    std::conditional_t<(sizeof(int) > 2), long, short> a = 5;\n'
            '    typename std::conditional<(sizeof(char) > 2), long, short>::type b = 6;\n'
            '    Size<2 + 3> five;\n'
            '    Size<sizeof(int) * 2> eight;\n'
            '    printf("%d %d %d %d\\n", (int)sizeof(a), (int)sizeof(b), (int)(sizeof(five) / sizeof(int)), (int)(sizeof(eight) / sizeof(int)));\n'
            '    printf("%d %d %d\\n", Pick<(1 > 2)>::value, Pick<(3 > 2)>::value, Pick<sizeof(long) == 8>::value);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '8 2 5 8\n2 1 1\n')

    def test_variable_templates_that_are_assigned(self) -> None:
        'a variable template that is assigned: one object for each set of arguments'
        printed = _built_and_run(
            '// a variable template that is assigned: one object for each set of arguments\n'
            '#include <cstdio>\n'
            'template <class T> T total = T(0);\n'
            'template <class T> int count_of = 0;\n'
            'template <class T, int N> T scaled = T(N) * 2;\n'
            'template <class T> void add(T v) { total<T> += v; count_of<T>++; }\n'
            'int main() {\n'
            '    add(3); add(4); add(1.5); add(2.5); add(10L);\n'
            '    total<int> += 100;\n'
            '    scaled<double, 3> += 0.5;\n'
            '    printf("%d %d %.1f %d %ld %d\\n", total<int>, count_of<int>, total<double>, count_of<double>, total<long>, count_of<long>);\n'
            '    printf("%.1f %d %d\\n", scaled<double, 3>, scaled<int, 4>, scaled<int, 5>);\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '107 2 4.0 2 10 1\n6.5 8 10\n')

    def test_a_refusal_names_the_line_it_was_written_on(self) -> None:
        # Counted in the pasted unit, a program of five lines under
        # `#include <string>` was refused on line 1093.
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "kept.cpp"
            path.write_text(
                "#include <string>\n"
                "struct S { std::string name; int n; };\n"
                "\n"
                "static S kept = {\"ab\", 4};\n"
                "int main() { return kept.n; }\n",
                encoding="utf-8",
            )
            with self.assertRaises(CppTranslationError) as caught:
                translate_unity((path,), (), "darwin-arm64")
        self.assertEqual(caught.exception.line, 4)
        self.assertEqual(Path(caught.exception.filename).name, "kept.cpp")

    def test_an_unnamed_parameter_of_two_words_is_all_type(self) -> None:
        out = translate(
            "const char *kind(long) { return \"l\"; }\n"
            "const char *kind(long long) { return \"ll\"; }\n"
            "const char *kind(unsigned) { return \"u\"; }\n"
            "const char *kind(unsigned long) { return \"ul\"; }\n"
            "int main() { return kind(1L)[0] + kind(1LL)[0]; }\n",
            "k.cpp",
        )
        self.assertIn("kind__1__long(1L)", out)
        self.assertIn("kind__1__long_long(1LL)", out)

    def test_arguments_reach_main_on_windows(self) -> None:
        # Refused by name before: Windows hands a program no arguments, so
        # the `main` it starts splits the command line and calls this one.
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "args.cpp"
            path.write_text(
                "#include <iostream>\n#include <string>\n#include <vector>\n"
                "int main(int argc, char **argv) {\n"
                "    std::vector<std::string> args(argv, argv + argc);\n"
                "    for (const auto &a : args) std::cout << a << \"\\n\";\n"
                "    return argc;\n"
                "}\n",
                encoding="utf-8",
            )
            for target in ("windows-x86_64", "windows-arm64"):
                built = Path(scratch) / f"args-{target}.exe"
                compile_c_native(path, built, target=target, clean=True)
                self.assertIn(b"GetCommandLineA", built.read_bytes())


class WhatAnExpressionIs(unittest.TestCase):
    """The passes of the round that read what an expression is."""

    def test_a_block_that_redeclares_a_name_means_its_own(self) -> None:
        from py2bin import cpp_frontend

        known = {"v": "vector__int", "w": "string"}
        kept = cpp_frontend._without_the_shadowed(
            "{ int v = (int)thrown; use(v, w); }", dict(known), {"string": None}
        )
        self.assertEqual(kept, {"w": "string"})
        # Declared one block further in, it is that block's and not this one's.
        kept = cpp_frontend._without_the_shadowed(
            "{ use(v); { int v = 3; use(v); } }", dict(known), {}
        )
        self.assertEqual(kept, known)
        # And a comparison is not a declaration.
        kept = cpp_frontend._without_the_shadowed(
            "{ if (x * v == 3) use(v); }", dict(known), {}
        )
        self.assertEqual(kept, known)

    def test_a_cast_a_call_is_made_through_is_given_a_name(self) -> None:
        from py2bin import cpp_frontend

        out = cpp_frontend._name_what_a_cast_is_called_through(
            "void f(Shape *p) { int a = 1; use(((Rect *)(p))->name()); }"
        )
        self.assertIn("Rect *__py2bin_as_1 = (Rect *)(p);", out)
        self.assertIn("use(__py2bin_as_1->name());", out)
        self.assertLess(out.index("__py2bin_as_1 ="), out.index("use("))

    def test_a_cast_in_a_loop_or_after_an_assignment_is_left(self) -> None:
        from py2bin import cpp_frontend

        for text in (
            # The condition runs again, and `p` is not what it was.
            "void f(Shape *p) { while (((Rect *)(p))->more()) p = p->next; }",
            "void f(Shape *p) { for (;;) ((Rect *)(p))->step(); }",
            # Set in the statement that casts it.
            "void f(Shape *p) { if ((p = next()) && ((Rect *)(p))->ok()) go(); }",
            # A `for`'s own semicolons are not where a statement starts.
            "void f(Shape *p) { for (int i = 0; i < ((Rect *)(p))->size(); i++) go(); }",
            # A member's initialiser is not a statement at all.
            "struct S { Shape *p; int n = ((Rect *)(p))->size(); };",
        ):
            self.assertEqual(
                cpp_frontend._name_what_a_cast_is_called_through(text), text
            )

    def test_a_cast_to_a_reference_is_the_address_read_through(self) -> None:
        out = translate(
            "struct Shape { int id; };\n"
            "struct Rect : Shape { int w; };\n"
            "int width(Shape &sh) { return static_cast<Rect &>(sh).w; }\n",
            "r.cpp",
        )
        self.assertNotIn("Rect &", out)
        self.assertRegex(out, r"\(\s*\*\s*\(\s*\(\s*(?:struct\s+)?Rect\s*\*\s*\)")

    def test_move_without_its_qualifier_is_the_standard_one(self) -> None:
        from py2bin import cpp_frontend

        said = "using namespace std;\nvoid f(string a) { keep(move(a)); }\n"
        self.assertIn("keep(a)", cpp_frontend._strip_moves(said))
        # Not where the file never said whose names it means.
        unsaid = "void f(string a) { keep(move(a)); }\n"
        self.assertEqual(cpp_frontend._strip_moves(unsaid), unsaid)
        # Nor where the program has a `move` of its own.
        own = (
            "using namespace std;\nstruct P { void move(int dx); };\n"
            "int move(int x);\nint g() { return move(3); }\n"
        )
        self.assertEqual(cpp_frontend._strip_moves(own), own)

    def test_a_range_moved_is_not_the_cast(self) -> None:
        from py2bin import cpp_frontend

        text = "void f() { std::move(a.begin(), a.end(), b.begin()); g(std::move(x)); }"
        out = cpp_frontend._strip_moves(text)
        self.assertIn("std::move(a.begin(), a.end(), b.begin())", out)
        self.assertIn("g(x)", out)


class WhatAnExpressionIsWhenRun(unittest.TestCase):
    """Programs of the round, built and run: each printed what clang++'s build of it printed."""

    def test_a_virtual_answer_kept_from_a_pointer(self) -> None:
        "string a = s->name(); through a base pointer answers the derived class's string."
        printed = _built_and_run(
            "// string a = s->name(); through a base pointer answers the derived class's string.\n"
            '#include <cstdio>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'class Shape { public: virtual ~Shape() {} virtual string name() const { return "shape"; } };\n'
            'class Rect : public Shape { public: Rect() {} string name() const override { return "rect"; } };\n'
            'string outside(const Shape &s) { string n = s.name(); return n; }\n'
            'int main() { Shape *s = new Rect(); string a = s->name(); printf("%s %s\\n", a.c_str(), outside(*s).c_str()); delete s; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'rect rect\n')

    def test_a_free_function_named_like_a_method(self) -> None:
        "auto d = length(p); is the function the file declares, not some class's length()."
        printed = _built_and_run(
            "// auto d = length(p); is the function the file declares, not some class's length().\n"
            '#include <cstdio>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'struct P { double x, y; };\n'
            'double length(const P &p) { return p.x + p.y + 0.5; }\n'
            'double size(int n) { return n / 4.0; }\n'
            'int *find(int *a, int n, int v) { for (int i = 0; i < n; ++i) if (a[i] == v) return &a[i]; return nullptr; }\n'
            'double at(int i) { return i * 1.5; }\n'
            'int main() { P p{1.25, 2.0}; int arr[3] = {4, 5, 6}; string s = "abc"; vector<int> v = {1};\n'
            '  auto d = length(p); auto z = size(3); auto q = find(arr, 3, 5); auto e = at(3);\n'
            '  printf("%.2f %.2f %d %.2f %d %d\\n", d, z, *q, e, (int)s.length(), (int)v.size()); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3.75 0.75 5 4.50 3 1\n')

    def test_the_address_of_a_reference_in_parentheses(self) -> None:
        '&(sh) and &(m): the parentheses change nothing about whose address it is.'
        printed = _built_and_run(
            '// &(sh) and &(m): the parentheses change nothing about whose address it is.\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'struct Shape { int id = 1; virtual ~Shape() {} };\n'
            'struct Rect : Shape { int w = 5; };\n'
            'int main() {\n'
            '    Rect r;\n'
            '    Shape &sh = r;\n'
            '    Rect *d = (Rect *)&(sh);\n'
            '    cout << d->w << "\\n";\n'
            '    int n = 7; int &m = n; int *ip = &(m);\n'
            '    *ip = 9;\n'
            '    cout << n << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '5\n9\n')

    def test_the_address_of_a_reference_under_a_cast(self) -> None:
        '(Rect *)&sh where sh is a reference: the address of what it names.'
        printed = _built_and_run(
            '// (Rect *)&sh where sh is a reference: the address of what it names.\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'struct Shape { int id = 1; virtual ~Shape() {} virtual int area() const { return 1; } };\n'
            'struct Rect : Shape { int w = 5; int area() const override { return w; } int width() const { return w; } };\n'
            'int main() {\n'
            '    Rect r;\n'
            '    Shape &sh = r;\n'
            '    Shape *q = &sh;\n'
            '    cout << q->area() << "\\n";\n'
            '    Rect *d = (Rect *)&sh;\n'
            '    cout << d->w << "\\n";\n'
            '    Rect *e = (Rect *)(&sh);\n'
            '    cout << e->width() << "\\n";\n'
            '    const Shape *c = (const Shape *)&sh;\n'
            '    cout << c->id << "\\n";\n'
            '    int n = 7; int &m = n; long *lp = (long *)&m; int *ip = (int *)&m;\n'
            '    cout << *ip << (lp != nullptr) << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '5\n5\n5\n1\n71\n')

    def test_a_catch_parameter_named_like_a_later_object(self) -> None:
        "catch (int v) ahead of vector<int> v: the handler's v is its own."
        printed = _built_and_run(
            "// catch (int v) ahead of vector<int> v: the handler's v is its own.\n"
            '#include <iostream>\n'
            '#include <vector>\n'
            '#include <stdexcept>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    for (int i = 0; i < 2; i++) {\n'
            '        try { if (i) throw 7; throw runtime_error("r"); }\n'
            '        catch (int v) { cout << "int " << v << "\\n"; }\n'
            '        catch (const exception &e) { cout << e.what() << "\\n"; }\n'
            '    }\n'
            '    vector<int> v(3);\n'
            '    cout << v.size() << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'r\nint 7\n3\n')

    def test_a_method_called_through_a_cast(self) -> None:
        'static_cast<Rect &>(sh).name() and static_cast<Rect *>(p)->name(): the cast is given a name and the call made on it.'
        printed = _built_and_run(
            '// static_cast<Rect &>(sh).name() and static_cast<Rect *>(p)->name(): the cast is given a name and the call made on it.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct Shape { virtual ~Shape() {} virtual double area() const = 0; };\n'
            'struct Rect : Shape { double w, h; Rect(double a, double b) : w(a), h(b) {} double area() const override { return w * h; } string name() const { return "rect"; } };\n'
            'int main() {\n'
            '    Rect r(2, 3);\n'
            '    Shape &sh = r;\n'
            '    cout << sh.area() << " " << static_cast<Rect &>(sh).name() << "\\n";\n'
            '    Shape *p = &r;\n'
            '    cout << static_cast<Rect *>(p)->name() << "\\n";\n'
            '    if (Rect *q = dynamic_cast<Rect *>(p)) cout << q->w << " " << static_cast<const Rect &>(sh).area() << "\\n";\n'
            '    string kept = static_cast<Rect *>(p)->name();\n'
            '    cout << kept << kept.size() << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '6 rect\nrect\n2 6\nrect4\n')

    def test_an_arrow_on_an_optional_reaches_the_item(self) -> None:
        "got->value() on an optional<Item> is Item::value, not the optional's own value()."
        printed = _built_and_run(
            "// got->value() on an optional<Item> is Item::value, not the optional's own value().\n"
            '#include <iostream>\n'
            '#include <optional>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct Item { string name; int qty; double value() const { return qty * 2.5; } };\n'
            'optional<Item> take(int n) { if (n < 0) return nullopt; Item out{"bolt", n}; return out; }\n'
            'int main() { if (auto got = take(2)) cout << "got " << got->qty << " " << got->name << " worth " << got->value() << "\\n";\n'
            '  cout << take(-1).has_value() << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'got 2 bolt worth 5\n0\n')

    def test_an_item_returned_as_an_optional_from_a_method(self) -> None:
        'return out; on an Item from a method answering optional<Item> builds the optional.'
        printed = _built_and_run(
            '// return out; on an Item from a method answering optional<Item> builds the optional.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <optional>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'struct Item { string id; string name; int qty; double price; double value() const { return qty * price; } };\n'
            'class Inv {\n'
            '    vector<Item> items;\n'
            'public:\n'
            '    bool add(const Item &i) { items.push_back(i); return true; }\n'
            '    optional<Item> take(const string &id, int n) {\n'
            '        for (auto &it : items) if (it.id == id && it.qty >= n) { it.qty -= n; Item out = it; out.qty = n; return out; }\n'
            '        return nullopt;\n'
            '    }\n'
            '};\n'
            'int main() {\n'
            '    Inv inv;\n'
            '    cout << inv.add({"A1", "bolt", 50, 0.25}) << "\\n";\n'
            '    if (auto got = inv.take("A1", 2)) cout << "got " << got->qty << " " << got->name << " worth " << got->value() << "\\n";\n'
            '    cout << inv.take("C3", 2).has_value() << inv.take("A1", 1).has_value() << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1\ngot 2 bolt worth 0.5\n01\n')

    def test_a_holder_of_a_derived_class_returned(self) -> None:
        'return make_unique<Add>(move(l), move(r)); from a function answering unique_ptr<Expr>, with move unqualified.'
        printed = _built_and_run(
            '// return make_unique<Add>(move(l), move(r)); from a function answering unique_ptr<Expr>, with move unqualified.\n'
            '#include <iostream>\n'
            '#include <memory>\n'
            'using namespace std;\n'
            'struct Expr { virtual ~Expr() {} virtual int eval() const = 0; };\n'
            'struct Num : Expr { int v; Num(int x) : v(x) {} int eval() const override { return v; } };\n'
            'struct Add : Expr { unique_ptr<Expr> l, r; Add(unique_ptr<Expr> a, unique_ptr<Expr> b) : l(move(a)), r(move(b)) {} int eval() const override { return l->eval() + r->eval(); } };\n'
            'unique_ptr<Expr> make(int a, int b) {\n'
            '    unique_ptr<Expr> l = make_unique<Num>(a);\n'
            '    unique_ptr<Expr> r = make_unique<Num>(b);\n'
            '    return make_unique<Add>(move(l), move(r));\n'
            '}\n'
            'int main() { cout << make(3, 4)->eval() << "\\n"; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '7\n')

    def test_a_declaration_in_a_condition(self) -> None:
        'if (auto got = take(2)), if (init; cond), while (T x = next()): a name declared where it is tested.'
        printed = _built_and_run(
            '// if (auto got = take(2)), if (init; cond), while (T x = next()): a name declared where it is tested.\n'
            '#include <cstdio>\n'
            '#include <optional>\n'
            '#include <string>\n'
            '#include <memory>\n'
            'using namespace std;\n'
            'struct Item { string name; int qty; };\n'
            'optional<Item> take(int n) { if (n < 0) return nullopt; Item out{"bolt", n}; return out; }\n'
            'int *find(int *a, int n, int v) { for (int i = 0; i < n; ++i) if (a[i] == v) return &a[i]; return nullptr; }\n'
            'int main() { int arr[3] = {4, 5, 6};\n'
            '  if (auto got = take(2)) printf("got %d %s\\n", got->qty, got->name.c_str()); else printf("none\\n");\n'
            '  if (auto got = take(-1)) { printf("got %d\\n", got->qty); } else { printf("none\\n"); }\n'
            '  if (auto p = find(arr, 3, 5)) printf("at %d\\n", (int)(p - arr));\n'
            '  if (int *p = find(arr, 3, 9)) printf("at %d\\n", *p); else printf("missing\\n");\n'
            '  if (auto sp = make_shared<int>(7)) printf("%d\\n", *sp);\n'
            '  if (int k = arr[0] - 4) printf("nz %d\\n", k); else printf("zero %d\\n", k);\n'
            '  return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'got 2 bolt\nnone\nat 1\nmissing\n7\nzero 0\n')

    def test_a_local_reference_called_in_a_stream(self) -> None:
        'Named &n = b; cout << n.label(): a reference the body declares is an object the stream can ask.'
        printed = _built_and_run(
            '// Named &n = b; cout << n.label(): a reference the body declares is an object the stream can ask.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'class Named { public: virtual string label() const { return "named"; } virtual ~Named() {} int n = 3; string plain() const { return "p"; } };\n'
            'class Both : public Named { public: string label() const override { return "both"; } };\n'
            'int main() { Both b; Named &n = b; cout << n.label() << n.plain() << "\\n"; const Named &c = b; cout << c.label().size() << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'bothp\n4\n')

    def test_vectors_compared_and_their_elements(self) -> None:
        'a == b and a < b on two vectors, beside a[0] < a[1] on their elements.'
        printed = _built_and_run(
            '// a == b and a < b on two vectors, beside a[0] < a[1] on their elements.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    vector<string> a = {"pear", "apple"}, b = {"pear", "apple"}, c = {"pear", "fig"};\n'
            '    vector<int> x = {1, 2, 3}, y = {1, 2, 4}, z = {1, 2};\n'
            '    cout << (a == b) << (a != c) << (a < c) << (c < a) << "\\n";\n'
            '    cout << (a[0] < a[1]) << (a[1] < a[0]) << (a[0] == b[0]) << (c[1] != a[1]) << "\\n";\n'
            '    cout << (x == y) << (x < y) << (z < x) << (x < z) << (x != z) << "\\n";\n'
            '    if (a[1] < c[1] && x[2] < y[2]) cout << "both\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1110\n0111\n01101\nboth\n')

    def test_optionals_compared(self) -> None:
        'a == b, a != c, c < a and == nullopt on optionals, and *a read through.'
        printed = _built_and_run(
            '// a == b, a != c, c < a and == nullopt on optionals, and *a read through.\n'
            '#include <iostream>\n'
            '#include <optional>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    optional<int> a = 3, b = 3, c;\n'
            '    cout << (a == b) << (a != c) << (c < a) << (a < c) << (c == nullopt) << (a != nullopt) << "\\n";\n'
            '    cout << *a + 1 << " " << a.value_or(9) << c.value_or(9) << "\\n";\n'
            '    optional<string> s = string("set");\n'
            '    cout << s->size() << *s << (s == nullopt) << "\\n";\n'
            '    *a = 10;\n'
            '    cout << *a << (a == b) << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '111011\n4 39\n3set0\n100\n')

    def test_a_range_moved_is_not_a_cast(self) -> None:
        "move(a) of one thing is the cast; a function of the program's own named move is its own."
        printed = _built_and_run(
            "// move(a) of one thing is the cast; a function of the program's own named move is its own.\n"
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            '#include <utility>\n'
            'using namespace std;\n'
            'struct Sink { vector<string> kept; void take(string s) { kept.push_back(std::move(s)); } };\n'
            'int main() {\n'
            '    Sink sink;\n'
            '    string a = "alpha", b = "beta";\n'
            '    sink.take(move(a));\n'
            '    sink.take(std::move(b));\n'
            '    vector<string> all = move(sink.kept);\n'
            '    cout << all.size() << all[0] << all[1] << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '2alphabeta\n')

    def test_a_c_function_printed_by_a_stream(self) -> None:
        'cout << sqrt(2.0): what a C library function answers is read from the header that declares it.'
        printed = _built_and_run(
            '// cout << sqrt(2.0): what a C library function answers is read from the header that declares it.\n'
            '#include <cmath>\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'int main() { cout << sqrt(2.0) << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1.41421\n')

    def test_a_map_of_maps_walked(self) -> None:
        'Two range-fors, the inner one over row.second - a member, not a name.'
        printed = _built_and_run(
            '// Two range-fors, the inner one over row.second - a member, not a name.\n'
            '#include <cstdio>\n'
            '#include <map>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() { map<int, map<string, int>> grid; grid[2]["x"] = 5; grid[1]["y"] = 6;\n'
            '  for (auto &row : grid) for (auto &cell : row.second) printf("%d %s %d\\n", row.first, cell.first.c_str(), cell.second); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1 y 6\n2 x 5\n')

    def test_a_range_for_over_what_a_method_answers(self) -> None:
        'for (const auto &i : sorted()) inside the class and for (auto &i : inv.sorted()) outside it.'
        printed = _built_and_run(
            '// for (const auto &i : sorted()) inside the class and for (auto &i : inv.sorted()) outside it.\n'
            '#include <algorithm>\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'struct Item { string sku; int qty; };\n'
            'class Inv { vector<Item> items;\n'
            'public:\n'
            '  void add(const Item &i) { items.push_back(i); }\n'
            '  vector<Item> sorted() const { vector<Item> out = items; sort(out.begin(), out.end(), [](const Item &a, const Item &b) { return a.qty > b.qty; }); return out; }\n'
            '  void report() const { for (const auto &it : sorted()) cout << it.sku << "=" << it.qty << " "; cout << "\\n"; }\n'
            '  const vector<Item> &all() const { return items; } };\n'
            'vector<int> evens(int n) { vector<int> v; for (int i = 0; i < n; i += 2) v.push_back(i); return v; }\n'
            'int main() { Inv inv; inv.add({"a", 1}); inv.add({"b", 5}); inv.report();\n'
            '  for (auto &it : inv.sorted()) cout << it.sku; cout << "\\n";\n'
            '  for (const Item &it : inv.all()) cout << it.qty; cout << "\\n";\n'
            '  for (int e : evens(7)) cout << e; cout << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'b=5 a=1 \nba\n15\n0246\n')

    def test_a_function_copied_from_a_function(self) -> None:
        'function<int(int)> again = slow; copies the holder and what it holds.'
        printed = _built_and_run(
            '// function<int(int)> again = slow; copies the holder and what it holds.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            '#include <functional>\n'
            '#include <utility>\n'
            'using namespace std;\n'
            'int twice(int x) { return 2 * x; }\n'
            'int main() {\n'
            '    vector<function<int(int)>> fs;\n'
            '    fs.push_back(twice);\n'
            '    fs.push_back([](int x) { return x + 1; });\n'
            '    int total = 0;\n'
            '    for (auto &f : fs) total += f(5);\n'
            '    cout << total << "\\n";\n'
            '    function<int(int)> slow = twice;\n'
            '    function<int(int)> again = slow;\n'
            '    cout << again(4) << "\\n";\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '16\n8\n')

    def test_a_cast_appended_to_a_string(self) -> None:
        'up += (char)toupper(c): the cast and what it casts are one operand.'
        printed = _built_and_run(
            '// up += (char)toupper(c): the cast and what it casts are one operand.\n'
            '#include <cctype>\n'
            '#include <cstdio>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() { string s = "hello World", up, low; int n = 65;\n'
            '  for (char c : s) up += (char)toupper(c);\n'
            '  for (char c : s) { low += (char)tolower((unsigned char)c); low += (char)(n + 1); }\n'
            '  up += (char)n; up += (char)-(-66);\n'
            '  string t = up + (char)33;\n'
            '  printf("%s %s %s\\n", up.c_str(), low.c_str(), t.c_str()); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'HELLO WORLDAB hBeBlBlBoB BwBoBrBlBdB HELLO WORLDAB!\n')

    def test_a_static_method_through_an_object(self) -> None:
        'c1.alive() and pc->alive() on a static method, beside set and vector sizes.'
        printed = _built_and_run(
            '// c1.alive() and pc->alive() on a static method, beside set and vector sizes.\n'
            '#include <cstdio>\n'
            '#include <set>\n'
            '#include <vector>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct Counter { static int live; int id; Counter() : id(++live) {} static int alive() { return live; } static const int limit = 3; };\n'
            'int Counter::live = 0;\n'
            'int main() { set<int> a = {5, 1, 9, 3}, b = {3, 4, 5, 6}; vector<string> x = {"p", "q"}, y = {"r"}, z;\n'
            '  Counter c1, c2; Counter *pc = &c2;\n'
            '  printf("%d %d %d %d %d\\n", (int)a.size(), (int)b.size(), (int)x.size(), (int)y.size(), (int)z.size());\n'
            '  printf("%d %d %d %d %d\\n", Counter::alive(), c1.alive(), pc->alive(), Counter::limit, pc->id); return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '4 4 2 1 0\n2 2 2 3 2\n')



class WhatACallIsHanded(unittest.TestCase):
    """Round I, the readers on their own: each answers from the text alone."""

    def test_a_later_declarator_is_found_where_it_stands(self) -> None:
        from py2bin import cpp_frontend as F

        text = "void f() { char c; }\nint main() { int a = -1, b = -1, c = -1; g(c); }"
        self.assertEqual(F._deduced_type("c", text, text.index("g(")), "int")
        self.assertEqual(F._deduced_type("c", text, text.index("}")), "char")

    def test_a_comma_expression_declares_nothing(self) -> None:
        from py2bin import cpp_frontend as F

        code = "void f() { x = a, c = 3; g(a, c); }"
        self.assertEqual(F._later_declarators(code, "c"), [])

    def test_a_number_first_operator_is_a_named_function(self) -> None:
        from py2bin import cpp_frontend as F

        text = (
            "struct V { double x; };\n"
            "V operator*(double k, const V &v) { V r; r.x = k * v.x; return r; }\n"
            "int main() { V a; double h = 2; V b = 2.0 * a; V c = h * a; double d = h * 2.0; return 0; }\n"
        )
        out = F._number_first_operators(text)
        self.assertNotIn("operator*", out)
        self.assertIn("V b = __py2bin_number_op_mul__V(2.0, a);", out)
        self.assertIn("V c = __py2bin_number_op_mul__V(h, a);", out)
        self.assertIn("double d = h * 2.0;", out)

    def test_the_middle_of_a_product_is_left_alone(self) -> None:
        from py2bin import cpp_frontend as F

        text = (
            "struct V { double x; };\n"
            "V operator*(double k, const V &v) { V r; r.x = k * v.x; return r; }\n"
            "int main() { V a; double h = 2; V b = h * 2.0 * a; return 0; }\n"
        )
        self.assertIn("V b = h * 2.0 * a;", F._number_first_operators(text))

    def test_a_listed_answer_is_given_its_type(self) -> None:
        from py2bin import cpp_frontend as F

        text = (
            "struct V { double x, y; };\n"
            "V mk(int k) { if (k < 0) return {0, 0}; return {k + 0.5, k * 2.0}; }\n"
            "int n() { return {}; }\n"
            "int main() { auto f = [](int k) -> V { return {1, 2}; }; return 0; }\n"
        )
        out = F._name_listed_answers(text)
        self.assertIn("return V {0, 0};", out)
        self.assertIn("return V {k + 0.5, k * 2.0};", out)
        self.assertIn("-> V { return {1, 2}; }", out)

    def test_inherited_constructors_are_written_out(self) -> None:
        from py2bin import cpp_frontend as F

        text = (
            "struct A { int n; explicit A(int k) : n(k) {} A(int k, int j = 2) : n(k + j) {} A(const A &o) : n(o.n) {} };\n"
            "struct D : public A { using A::A; int twice() { return n * 2; } };\n"
        )
        out = F._inherited_constructors(text)
        self.assertNotIn("using A::A", out)
        self.assertIn("D(int k) : A(k) {}", out)
        self.assertIn("D(int k, int j = 2) : A(k, j) {}", out)
        self.assertNotIn("D(const A &o)", out)

    def test_a_constexpr_constructor_is_a_constructor(self) -> None:
        from py2bin import cpp_frontend as F

        out = F._strip_constexpr("struct V { int a; constexpr V(int x) : a(x) {} constexpr int twice() const { return a * 2; } };")
        self.assertIn(" V(int x) : a(x) {}", out)
        self.assertNotIn("const V(int x)", out)
        self.assertIn("const int twice()", out)
class WhatACallIsHandedWhenRun(unittest.TestCase):
    """Round I: what a call is handed - a literal for a string, a reference through a table, a base's answer - and what a read that fails leaves behind. Each program's output is clang++'s."""

    def test_a_base_call_added_to_a_literal(self) -> None:
        '`"square(" + Rect::name() + ")"` - the base\'s own method, named, answers an object and is an operand.'
        printed = _built_and_run(
            '// `"square(" + Rect::name() + ")"` - the base\'s own method, named, answers an object and is an operand.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct Shape { virtual ~Shape() {} virtual string name() const { return "shape"; } };\n'
            'struct Rect : Shape { string name() const override { return "rect"; } };\n'
            'struct Square : Rect { string name() const override { return "square(" + Rect::name() + ")"; } };\n'
            'int main() {\n'
            '    Square s; Shape &r = s;\n'
            '    cout << r.name() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'square(rect)\n')

    def test_a_choice_of_literals_added_to_a_string(self) -> None:
        '`(fresh ? "new " : "restock ") + sku` - either arm is a literal, and the string\'s + is still the one meant.'
        printed = _built_and_run(
            '// `(fresh ? "new " : "restock ") + sku` - either arm is a literal, and the string\'s + is still the one meant.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'void note(const string &s) { cout << s << "\\n"; }\n'
            'int main() {\n'
            '    string sku = "bolt"; bool inserted = true;\n'
            '    note((inserted ? "new " : "restock ") + sku);\n'
            '    inserted = false;\n'
            '    string t = (inserted ? "new " : "restock ") + sku + "!";\n'
            '    cout << t << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'new bolt\nrestock bolt!\n')

    def test_a_constexpr_constructor(self) -> None:
        'A constructor marked constexpr is a constructor, and an object built by one at file scope is an object.'
        printed = _built_and_run(
            '// A constructor marked constexpr is a constructor, and an object built by one at file scope is an object.\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'struct Version {\n'
            '    int major, minor;\n'
            '    constexpr Version(int a, int b) : major(a), minor(b) {}\n'
            '    constexpr bool newer(const Version &o) const { return major > o.major || (major == o.major && minor > o.minor); }\n'
            '};\n'
            'constexpr Version current(2, 5);\n'
            'int main() {\n'
            '    Version old(1, 9);\n'
            '    cout << current.newer(old) << old.newer(current) << current.major << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '102\n')

    def test_a_copy_of_what_a_map_iterator_points_at(self) -> None:
        "`pair<string, int> p = *it;` - the star is the iterator's own, and the copy is of the element."
        printed = _built_and_run(
            "// `pair<string, int> p = *it;` - the star is the iterator's own, and the copy is of the element.\n"
            '#include <iostream>\n'
            '#include <map>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    map<string, int> m; m["a"] = 1; m["b"] = 2;\n'
            '    auto it = m.begin();\n'
            '    pair<string, int> p = *it;\n'
            '    ++it;\n'
            '    cout << p.first << p.second << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a1\n')

    def test_a_failed_read_from_a_file(self) -> None:
        'The same from a file: `>> n` at a word that is not a number fails and leaves the word to be read as one.'
        printed = _built_and_run(
            '// The same from a file: `>> n` at a word that is not a number fails and leaves the word to be read as one.\n'
            '#include <fstream>\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    { ofstream out("a_failed_read_probe.txt"); out << "12 x 7\\n-3.5e1 +4 end\\n"; }\n'
            '    ifstream in("a_failed_read_probe.txt");\n'
            '    int a = -1, b = -1, c = -1; string w = "kept";\n'
            '    in >> a >> b >> c >> w;\n'
            '    cout << a << " " << b << " " << c << " " << w << " " << in.fail() << "\\n";\n'
            '    in.clear();\n'
            "    double d = 1; long l = 2; string word; int past = 99; char ch = '?';\n"
            '    in >> word >> c >> d >> l >> word >> past >> ch;\n'
            '    cout << word << " " << c << " " << d << " " << l << " " << past << " " << ch << " " << in.fail() << "\\n";\n'
            '    ifstream again("a_failed_read_probe.txt");\n'
            '    int total = 0, v = 5;\n'
            '    while (again >> v) total += v;\n'
            '    cout << total << " " << v << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '12 0 -1 kept 1\nend 7 -35 4 99 ? 1\n12 0\n')

    def test_a_failed_read_from_a_string(self) -> None:
        'What a failed read stores: 0 where there was something that is not a number, nothing where the stream had already failed or ended.'
        printed = _built_and_run(
            '// What a failed read stores: 0 where there was something that is not a number, nothing where the stream had already failed or ended.\n'
            '#include <iostream>\n'
            '#include <sstream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    istringstream in("12 x 7");\n'
            '    int a = -1, b = -1, c = -1; string w = "kept"; char ch = \'?\'; double d = 2.5;\n'
            '    in >> a >> b >> c >> w >> ch >> d;\n'
            '    cout << a << " " << b << " " << c << " " << w << " " << ch << " " << d << " " << in.fail() << "\\n";\n'
            '    istringstream done("5");\n'
            '    int x = -1, y = -1; string z = "same";\n'
            '    done >> x >> y;\n'
            '    cout << x << " " << y << " " << done.fail() << "\\n";\n'
            '    done.clear();\n'
            '    done >> z;\n'
            '    cout << z << done.fail() << "\\n";\n'
            '    stringstream both; both << "3.5 word";\n'
            '    double f = 0; int n = 9; string s;\n'
            '    both >> f >> n;\n'
            '    cout << f << " " << n << " " << both.fail() << "\\n";\n'
            '    both.clear(); both >> s; cout << s << "\\n";\n'
            '    int total = 0, v; istringstream nums("1 2 3 oops 4");\n'
            '    while (nums >> v) total += v;\n'
            '    cout << total << " " << v << "\\n";\n'
            '    string line = "untouched"; getline(nums, line); cout << line << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '12 0 -1 kept ? 2.5 1\n5 -1 1\nsame1\n3.5 0 1\nword\n6 0\nuntouched\n')

    def test_a_literal_added_to_an_element(self) -> None:
        '`"a" + v[1]` on a vector of strings.'
        printed = _built_and_run(
            '// `"a" + v[1]` on a vector of strings.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            '#include <map>\n'
            'using namespace std;\n'
            'struct B { string n = "bn"; virtual ~B() {} virtual string name() const { return "base"; } string tag() const { return "tag"; } };\n'
            'string f() { return "eff"; }\n'
            '\n'
            'int main() { vector<string> v = {"p", "q"}; string a = "a" + v[1]; cout << a << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'aq\n')

    def test_a_method_on_what_a_subscript_reaches(self) -> None:
        '`graph["a"].insert("b");` - a method answering an object, called on what a container\'s [] reaches and its answer dropped.'
        printed = _built_and_run(
            '// `graph["a"].insert("b");` - a method answering an object, called on what a container\'s [] reaches and its answer dropped.\n'
            '#include <iostream>\n'
            '#include <map>\n'
            '#include <set>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    map<string, set<string>> graph;\n'
            '    graph["a"].insert("b"); graph["a"].insert("c"); graph["b"].insert("a"); graph["a"].insert("b");\n'
            '    for (const auto &kv : graph) { cout << kv.first << ":"; for (const auto &s : kv.second) cout << s; cout << " "; }\n'
            '    cout << graph["a"].size() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a:bc b:a 2\n')

    def test_a_number_times_an_object(self) -> None:
        '`2.0 * a` - an operator whose left operand is a number is a function, and the use of it a call.'
        printed = _built_and_run(
            '// `2.0 * a` - an operator whose left operand is a number is a function, and the use of it a call.\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'struct Vec2 { double x, y; Vec2 operator*(double k) const { return {x * k, y * k}; } };\n'
            'Vec2 operator*(double k, const Vec2 &v) { return v * k; }\n'
            'Vec2 operator+(const Vec2 &a, const Vec2 &b) { return {a.x + b.x, a.y + b.y}; }\n'
            'int main() {\n'
            '    Vec2 a{1, 2};\n'
            '    Vec2 b = 2.0 * a;\n'
            '    Vec2 c = a * 3.0 + b;\n'
            '    cout << b.x << b.y << " " << c.x << c.y << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '24 510\n')

    def test_a_reference_parameter_returned_by_value(self) -> None:
        '`string same(const string &s) const { return s; }` - a method answering a copy of what it was handed.'
        printed = _built_and_run(
            '// `string same(const string &s) const { return s; }` - a method answering a copy of what it was handed.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct P { string id(const string &s) const { return s; } string twice(const string &s) { string t = s; return t + s; } };\n'
            'struct V { virtual ~V() {} virtual string id(const string &s) const { return s; } virtual string keep(const string &s) { return s; } };\n'
            'int main() { P p; V v; string k = "ab"; cout << p.id(k) << p.twice(k) << v.id(k) << v.keep(k) << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'ababababab\n')

    def test_a_string_stream_cleared(self) -> None:
        'A read that fails leaves the stream failed and what it could not read where it was; clear() lets the next read try again.'
        printed = _built_and_run(
            '// A read that fails leaves the stream failed and what it could not read where it was; clear() lets the next read try again.\n'
            '#include <iostream>\n'
            '#include <sstream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    istringstream bad("12 x 7");\n'
            '    int v1 = 0, v2 = -1; string word;\n'
            '    bad >> v1 >> v2;\n'
            '    cout << v1 << v2 << bad.fail() << "\\n";\n'
            '    bad.clear();\n'
            '    bad >> word >> v2;\n'
            '    cout << word << v2 << bad.fail() << bad.bad() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1201\nx700\n')

    def test_a_template_copying_what_an_iterator_points_at(self) -> None:
        "The same inside a function template handed a map's iterators."
        printed = _built_and_run(
            "// The same inside a function template handed a map's iterators.\n"
            '#include <iostream>\n'
            '#include <map>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'template <typename It> int total(It first, It last) { int t = 0; while (first != last) { pair<string, int> one = *first; t += one.second; ++first; } return t; }\n'
            'int main() {\n'
            '    map<string, int> m; m["a"] = 1; m["b"] = 2;\n'
            '    cout << total(m.begin(), m.end()) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '3\n')

    def test_a_third_declarator_read_into(self) -> None:
        '`int a, b, c; in >> c;` - `c` has no type in front of it, and is still the `int` declared here and not a `char c` in some header.'
        printed = _built_and_run(
            '// `int a, b, c; in >> c;` - `c` has no type in front of it, and is still the `int` declared here and not a `char c` in some header.\n'
            '#include <iostream>\n'
            '#include <sstream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    istringstream in("1 2 3 4 5 6");\n'
            '    int a = -1, b = -1, c = -1;\n'
            '    in >> a; in >> b; in >> c;\n'
            '    int q = -1; int c2 = -1, d = -1, e = -1;\n'
            '    in >> q; in >> d; in >> e;\n'
            '    cout << a << b << c << q << d << e << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '123456\n')

    def test_a_vector_built_from_a_map(self) -> None:
        "A vector built from a map's begin() and end(): each element is a copy of what the iterator's own * answers."
        printed = _built_and_run(
            "// A vector built from a map's begin() and end(): each element is a copy of what the iterator's own * answers.\n"
            '#include <iostream>\n'
            '#include <map>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'int main() {\n'
            '    map<string, int> counts; counts["b"] = 2; counts["a"] = 5; counts["c"] = 1;\n'
            '    vector<pair<string, int>> all(counts.begin(), counts.end());\n'
            '    for (const auto &p : all) cout << p.first << p.second << " ";\n'
            '    cout << all.size() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a5 b2 c1 3\n')

    def test_a_virtual_method_handed_a_literal(self) -> None:
        'A virtual method taking a `const string &`, called through a reference to the base with a literal.'
        printed = _built_and_run(
            '// A virtual method taking a `const string &`, called through a reference to the base with a literal.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            "struct B { virtual ~B() {} virtual string pad(const string &s, int n) const { return s + string(n, '.'); } };\n"
            'struct D : B { string pad(const string &s, int n) const override { return s; } };\n'
            'int main() { D d; B &b = d; cout << b.pad("ab", 2) << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'ab\n')

    def test_an_inherited_constructor(self) -> None:
        "`using Animal::Animal;` - the base's constructors are the derived class's."
        printed = _built_and_run(
            "// `using Animal::Animal;` - the base's constructors are the derived class's.\n"
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'class Animal {\n'
            'protected: string name;\n'
            'public:\n'
            '    explicit Animal(string n) : name(n) { cout << "+" << name << " "; }\n'
            '    virtual ~Animal() { cout << "-" << name << " "; }\n'
            '    virtual string speak() const = 0;\n'
            '};\n'
            'class Dog : public Animal {\n'
            'public:\n'
            '    using Animal::Animal;\n'
            '    string speak() const override { return name + " woofs"; }\n'
            '};\n'
            'int main() {\n'
            '    { Dog d("rex"); cout << d.speak() << " "; }\n'
            '    cout << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '+rex rex woofs -rex \n')

    def test_an_inherited_member_added_to_a_literal(self) -> None:
        '`"[" + n + "]"` where `n` is a member of the base.'
        printed = _built_and_run(
            '// `"[" + n + "]"` where `n` is a member of the base.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct B { string n = "bn"; };\n'
            'struct D : B { string mine() const { return "[" + n + "]"; } }; int main() { D d; cout << d.mine() << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[bn]\n')

    def test_an_inherited_member_through_this(self) -> None:
        '`"[" + this->n + "]"` where `n` is a member of the base.'
        printed = _built_and_run(
            '// `"[" + this->n + "]"` where `n` is a member of the base.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct B { string n = "bn"; };\n'
            'struct D : B { string mine() const { return "[" + this->n + "]"; } }; int main() { D d; cout << d.mine() << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, '[bn]\n')

    def test_base_calls_as_operands(self) -> None:
        "A base's method that answers an object: kept in a variable, added to a literal, asked for its size, through two levels of base."
        printed = _built_and_run(
            "// A base's method that answers an object: kept in a variable, added to a literal, asked for its size, through two levels of base.\n"
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct B { virtual ~B() {} virtual string name() const { return "base"; } virtual string pad(const string &s, int n) const { return s + string(n, \'.\'); } };\n'
            'struct M : B { string name() const override { return "mid<" + B::name() + ">"; } };\n'
            'struct D : M {\n'
            '    string name() const override { string inner = M::name(); string far = B::name(); return inner + "/" + far; }\n'
            '    string pad(const string &s, int n) const override { return "[" + B::pad(s, n) + "]" + B::pad("x", 1); }\n'
            '    int len() const { return (int)M::name().size(); }\n'
            '};\n'
            'int main() { D d; B &b = d; cout << b.name() << " " << b.pad("ab", 2) << " " << d.len() << "\\n"; return 0; }\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'mid<base>/base [ab..]x. 9\n')

    def test_brace_lists_returned_from_free_functions(self) -> None:
        '`return {a, b};` from a function at file scope: an aggregate, a class with a constructor, a vector.'
        printed = _built_and_run(
            '// `return {a, b};` from a function at file scope: an aggregate, a class with a constructor, a vector.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'struct Vec2 { double x, y; };\n'
            'struct Named { string name; int n; };\n'
            'struct Built { int a; Built(int x, int y) : a(x + y) {} };\n'
            'Vec2 mk(int k) { if (k < 0) return {0, 0}; return {k + 0.5, k * 2.0}; }\n'
            'Named label(const string &s) { return {s + "!", (int)s.size()}; }\n'
            'Built add(int x, int y) { return {x, y}; }\n'
            'vector<int> three(int k) { return {k, k + 1, k + 2}; }\n'
            'int main() {\n'
            '    Vec2 a = mk(1), z = mk(-1); Named n = label("hi"); Built b = add(2, 3); vector<int> v = three(7);\n'
            '    cout << a.x << a.y << z.x << " " << n.name << n.n << " " << b.a << " " << v[0] << v[2] << v.size() << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '1.520 hi!2 5 793\n')

    def test_inherited_constructors_beside_its_own(self) -> None:
        'Two inherited constructors beside one the class writes itself, which hands the base a literal for a `const string &`.'
        printed = _built_and_run(
            '// Two inherited constructors beside one the class writes itself, which hands the base a literal for a `const string &`.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'class Animal {\n'
            'protected: string name; int legs;\n'
            'public:\n'
            '    explicit Animal(string n) : name(n), legs(4) { cout << "+" << name << " "; }\n'
            '    Animal(const string &n, int l) : name(n), legs(l) { cout << "+" << name << l << " "; }\n'
            '    virtual ~Animal() { cout << "-" << name << " "; }\n'
            '    virtual string speak() const = 0;\n'
            '};\n'
            'class Dog : public Animal {\n'
            'public:\n'
            '    using Animal::Animal;\n'
            '    string speak() const override { return name + " woofs"; }\n'
            '};\n'
            'struct Bird : Animal {\n'
            '    using Animal::Animal;\n'
            '    Bird() : Animal("bird", 2) {}\n'
            '    string speak() const override { return name + " sings on " + to_string(legs); }\n'
            '};\n'
            'int main() {\n'
            '    { Dog d("rex"); Dog e("tri", 3); Bird b; Bird c("owl", 2); cout << d.speak() << " " << e.speak() << " " << b.speak() << " " << c.speak() << " "; }\n'
            '    cout << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '+rex +tri3 +bird2 +owl2 rex woofs tri woofs bird sings on 2 owl sings on 2 -owl -bird -tri -rex \n')

    def test_number_first_operators(self) -> None:
        'Operators with a number on the left, each answering from a brace list, beside the members that take the number on the right.'
        printed = _built_and_run(
            '// Operators with a number on the left, each answering from a brace list, beside the members that take the number on the right.\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'struct Vec2 {\n'
            '    double x, y;\n'
            '    Vec2 operator*(double k) const { return {x * k, y * k}; }\n'
            '    Vec2 operator+(const Vec2 &o) const { return {x + o.x, y + o.y}; }\n'
            '};\n'
            'Vec2 operator*(double k, const Vec2 &v) { return v * k; }\n'
            'Vec2 operator-(int k, const Vec2 &v) { return {k - v.x, k - v.y}; }\n'
            'double dot(const Vec2 &a, const Vec2 &b) { return a.x * b.x + a.y * b.y; }\n'
            'int main() {\n'
            '    Vec2 a{1, 2}; double h = 0.5; int n = 3;\n'
            '    Vec2 b = 2.0 * a;\n'
            '    Vec2 c = h * a + b;\n'
            '    Vec2 d = (h + 1) * a;\n'
            '    Vec2 e = n - a;\n'
            '    Vec2 f = a * 3.0 + 2 * b;\n'
            '    double plain = h * 2.0 * n;\n'
            '    cout << b.x << b.y << " " << c.x << c.y << " " << d.x << d.y << " " << e.x << e.y << " " << f.x << f.y << " " << plain << " " << dot(2.0 * a, b) << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '24 2.55 1.53 21 714 3 20\n')

    def test_references_bound_through_a_table(self) -> None:
        'Through a table: an object by reference, and numbers of other widths bound to `const double &` and `const long &`.'
        printed = _built_and_run(
            '// Through a table: an object by reference, and numbers of other widths bound to `const double &` and `const long &`.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            'using namespace std;\n'
            'struct Shape;\n'
            'struct Visitor { virtual ~Visitor() {} virtual void visit(Shape &s) = 0; virtual double scale(const double &by, const long &n) const { return by * (double)n; } };\n'
            'struct Shape { int sides; string name; };\n'
            'struct Counter : Visitor { int total = 0; void visit(Shape &s) override { total += s.sides; s.sides = 0; } };\n'
            'int main() {\n'
            '    Counter c; Visitor &v = c; Shape a{3, "tri"}, b{4, "quad"}; Shape *pb = &b;\n'
            '    v.visit(a); v.visit(*pb);\n'
            '    int i = 3; float f = 1.5f; short sh = 2;\n'
            '    cout << c.total << a.sides << b.sides << " " << v.scale(i, sh) << " " << v.scale(f, i) << " " << v.scale(2, 3) << " " << v.scale(i + 0.5, i * 2) << "\\n";\n'
            '    for (int k = 0; k < 2; ++k) cout << v.scale(k, k + 1) << " ";\n'
            '    cout << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '700 6 4.5 6 21\n0 2 \n')

    def test_virtual_methods_taking_references(self) -> None:
        'Virtual methods whose parameters are references - to a string, a vector, an int that is written to, a number bound from a literal.'
        printed = _built_and_run(
            '// Virtual methods whose parameters are references - to a string, a vector, an int that is written to, a number bound from a literal.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <vector>\n'
            'using namespace std;\n'
            'struct Sink {\n'
            '    virtual ~Sink() {}\n'
            '    virtual void take(const string &s, int &count) const = 0;\n'
            '    virtual string join(const vector<string> &parts, const string &sep) const { string out; for (size_t i = 0; i < parts.size(); ++i) { if (i) out += sep; out += parts[i]; } return out; }\n'
            '    virtual void bump(int &n, const double &by) { n += (int)by; }\n'
            '};\n'
            'struct Loud : Sink {\n'
            '    void take(const string &s, int &count) const override { cout << s << "! "; ++count; }\n'
            '    string join(const vector<string> &parts, const string &sep) const override { return "<" + Sink::join(parts, sep) + ">"; }\n'
            '};\n'
            'int main() {\n'
            '    Loud l; Sink &s = l; int n = 0; vector<string> v = {"a", "b", "c"};\n'
            '    s.take("hey", n); s.take(v[1], n); s.bump(n, 2.9);\n'
            '    cout << n << " " << s.join(v, "-") << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'hey! b! 4 <a-b-c>\n')

    def test_a_copy_read_through_a_cast(self) -> None:
        '`Rect copy = *static_cast<Rect *>(&b);` - a copy of the base part is an object of its own: copied as one, and destroyed.'
        printed = _built_and_run(
            '// `Rect copy = *static_cast<Rect *>(&b);` - a copy of the base part is an object of its own: copied as one, and destroyed.\n'
            '#include <iostream>\n'
            'using namespace std;\n'
            'struct A { int n; A(int k) : n(k) {} virtual ~A() { cout << "~A" << n << " "; } };\n'
            'struct B : A { B() : A(7) {} ~B() { cout << "~B "; } };\n'
            'int main() {\n'
            '    B b;\n'
            '    { A copy = *static_cast<A *>(&b); cout << copy.n << " "; }\n'
            '    { A *p = &b; A two = *p; cout << two.n << " "; }\n'
            '    { A three = *(A *)&b; cout << three.n << " "; }\n'
            '    { A four = static_cast<A &>(b); cout << four.n << " "; }\n'
            '    { A five = b; cout << five.n << " "; }\n'
            '    cout << "| ";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '7 ~A7 7 ~A7 7 ~A7 7 ~A7 7 ~A7 | ~B ~A7 ')




class WhatIsLeftOfAnException(unittest.TestCase):
    """The readers and writers on their own: each answers from the text."""

    def test_a_chain_is_cut_ahead_of_an_operand_that_throws(self) -> None:
        from py2bin import cpp_frontend as F

        made = F._in_the_order_written(
            [' cout << "a " << f(1) << " b " << g(2) << "\\n";'], {"f"}
        )
        self.assertEqual(
            [text.strip() for text, _checked in made],
            ['cout << "a ";', 'cout << f(1) << " b " << g(2) << "\\n";'],
        )
        self.assertEqual([checked for _text, checked in made], [False, False])

    def test_a_chain_with_nothing_ahead_of_the_call_is_left(self) -> None:
        from py2bin import cpp_frontend as F

        statement = ' cout << f(1) << " b\\n";'
        self.assertEqual(
            F._in_the_order_written([statement], {"f"}), [(statement, False)]
        )

    def test_a_shift_that_is_not_a_chain_is_left(self) -> None:
        from py2bin import cpp_frontend as F

        for statement in (
            " int r = bits << f(2) << 1;",
            " x = a << f(1), b << f(2);",
            " Log() << a << f(1);",
            " if (a < b) cout << a << f(1);",
        ):
            self.assertEqual(
                F._in_the_order_written([statement], {"f"}), [(statement, False)]
            )

    def test_a_returned_chain_keeps_its_return_on_the_last_piece(self) -> None:
        from py2bin import cpp_frontend as F

        made = F._in_the_order_written(
            [' return os << "[" << b.get(0) << "]";'], {"get"}
        )
        self.assertEqual(
            [text.strip() for text, _checked in made],
            ['os << "[";', 'return os << b.get(0) << "]";'],
        )

    def test_every_insertion_is_tested_where_an_inserter_can_throw(self) -> None:
        from py2bin import cpp_frontend as F

        made = F._in_the_order_written(
            [' cout << "a" << b << "c";'], {"operator<<"}
        )
        self.assertEqual(
            [(text.strip(), checked) for text, checked in made],
            [('cout << "a";', True), ("cout << b;", True), ('cout << "c";', True)],
        )

    def test_an_access_label_is_not_part_of_a_return_type(self) -> None:
        from py2bin import cpp_frontend as F

        self.assertEqual(F._result_spelling("public: ostream &"), "ostream &")
        self.assertEqual(F._result_spelling("static inline int"), "int")
        self.assertEqual(F._result_spelling("std::string"), "std::string")

    def test_empty_parentheses_at_file_scope_declare_a_function(self) -> None:
        from py2bin import cpp_frontend as F

        text = "string third();\nstring name;\nstring built(3, 'x');\n"
        found = F._file_scope_objects(text, {"string": None})
        self.assertEqual(sorted(found), ["built", "name"])

    def test_the_holder_is_declared_ahead_of_what_is_caught(self) -> None:
        out = translate(
            "struct Err { int code; Err(int c) : code(c) {} ~Err() {} };\n"
            "void f() { throw Err(1); }\n"
            "int main() { try { f(); } catch (const Err &e) { return e.code; } return 0; }\n",
            "t.cpp",
        )
        self.assertIn("__py2bin_caught__ctor(&__py2bin_held, __py2bin_in_flight", out)
        self.assertIn("static void __py2bin_release(int __kind, long long __at) {", out)
        self.assertIn("Err__delete((struct Err *)__at)", out)
        # On the way out by `return`, as on every other.
        self.assertRegex(out, r"__py2bin_caught__dtor\(&__py2bin_held\);\s*return")

    def test_a_bare_throw_puts_the_handlers_own_back_in_flight(self) -> None:
        out = translate(
            "int risky(int k) { if (k > 2) throw (int)k; return k; }\n"
            "int main() { try { try { risky(3); } catch (int n) { throw; } } catch (int n) { return n; } return 0; }\n",
            "t.cpp",
        )
        self.assertIn("__py2bin_in_flight = __py2bin_held.__at;", out)
        self.assertIn("__py2bin_kind = __py2bin_held.__kind;", out)
        # No classes in this file: the holder is three values and no more.
        self.assertIn("struct __py2bin_caught { long long __at; double __real; int __kind; };", out)


class WhatIsLeftOfAnExceptionWhenRun(unittest.TestCase):
    """What is left of an exception: the object's end, a rethrow's own exception, text ahead of a call that throws, an inserter that throws. Each program's output is clang++'s."""

    def test_thrown_objects_end_with_their_handler(self) -> None:
        'The exception object is destroyed when the handler that caught it is left - by its end, a return, a break, another exception - and kept by a rethrow.'
        printed = _built_and_run(
            '// The exception object is destroyed when the handler that caught it is left - by its end, a return, a break, another exception - and kept by a rethrow.\n'
            '#include <iostream>\n'
            '#include <string>\n'
            '#include <stdexcept>\n'
            'using namespace std;\n'
            'struct Err {\n'
            '    int code;\n'
            '    Err(int c) : code(c) { cout << "ctor " << code << "\\n"; }\n'
            '    Err(const Err &o) : code(o.code + 100) { cout << "copy " << code << "\\n"; }\n'
            '    virtual ~Err() { cout << "dtor " << code << "\\n"; }\n'
            '};\n'
            'struct Deep : Err {\n'
            '    string why;\n'
            '    Deep(int c, string w) : Err(c), why(w) {}\n'
            '    ~Deep() { cout << "deep gone " << why << "\\n"; }\n'
            '};\n'
            'void f(int k) {\n'
            '    if (k == 1) throw Err(1);\n'
            '    if (k == 2) throw Deep(2, "two");\n'
            '    if (k == 3) throw 42;\n'
            '    if (k == 4) throw runtime_error("four");\n'
            '}\n'
            'int by_return(int k) {\n'
            '    try { f(k); }\n'
            '    catch (const Err &e) { cout << "ret " << e.code << "\\n"; return e.code * 10; }\n'
            '    catch (...) { cout << "other\\n"; return -1; }\n'
            '    return 0;\n'
            '}\n'
            'void rethrower(int k) {\n'
            '    try { f(k); }\n'
            '    catch (Err &e) {\n'
            '        try { f(3); } catch (int n) { cout << "inner " << n << "\\n"; }\n'
            '        cout << "rethrow " << e.code << "\\n";\n'
            '        throw;\n'
            '    }\n'
            '}\n'
            'void changer(int k) {\n'
            '    try { f(k); }\n'
            '    catch (const Err &e) { cout << "change " << e.code << "\\n"; throw runtime_error("changed"); }\n'
            '}\n'
            'int main() {\n'
            '    for (int k = 1; k <= 4; ++k) { int r = by_return(k); cout << "by_return " << r << "\\n"; }\n'
            '    for (int k = 1; k <= 2; ++k) {\n'
            '        try { rethrower(k); }\n'
            '        catch (const Deep &d) { cout << "deep " << d.why << "\\n"; }\n'
            '        catch (const Err &e) { cout << "err " << e.code << "\\n"; }\n'
            '        cout << "--\\n";\n'
            '    }\n'
            '    try { changer(2); } catch (const exception &e) { cout << "got " << e.what() << "\\n"; }\n'
            '    for (int i = 0; i < 3; ++i) {\n'
            '        try { f(1); }\n'
            '        catch (Err e) { if (i == 1) { cout << "brk\\n"; break; } cout << "cont\\n"; continue; }\n'
            '    }\n'
            '    try { f(2); } catch (...) { cout << "any\\n"; }\n'
            '    try { try { f(1); } catch (...) { cout << "pass\\n"; throw; } }\n'
            '    catch (Err &e) { e.code = 7; cout << "outer " << e.code << "\\n"; }\n'
            '    cout << "end\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'ctor 1\nret 1\ndtor 1\nby_return 10\nctor 2\nret 2\ndeep gone two\ndtor 2\nby_return 20\nother\nby_return -1\nother\nby_return -1\nctor 1\ninner 42\nrethrow 1\nerr 1\ndtor 1\n--\nctor 2\ninner 42\nrethrow 2\ndeep two\ndeep gone two\ndtor 2\n--\nctor 2\nchange 2\ndeep gone two\ndtor 2\ngot changed\nctor 1\ncopy 101\ncont\ndtor 101\ndtor 1\nctor 1\ncopy 101\nbrk\ndtor 101\ndtor 1\nctor 2\nany\ndeep gone two\ndtor 2\nctor 1\npass\nouter 7\ndtor 7\nend\n')

    def test_an_exception_releases_what_it_holds(self) -> None:
        "A thrown object holding a counted member: every one thrown in a loop is taken apart, and the library's own are too."
        printed = _built_and_run(
            "// A thrown object holding a counted member: every one thrown in a loop is taken apart, and the library's own are too.\n"
            '#include <iostream>\n'
            '#include <vector>\n'
            '#include <string>\n'
            '#include <stdexcept>\n'
            'using namespace std;\n'
            'struct Tracker {\n'
            '    static int live;\n'
            '    string tag;\n'
            '    Tracker(const string &t) : tag(t) { ++live; }\n'
            '    Tracker(const Tracker &o) : tag(o.tag) { ++live; }\n'
            '    ~Tracker() { --live; }\n'
            '};\n'
            'int Tracker::live = 0;\n'
            'struct Problem {\n'
            '    Tracker t; int n;\n'
            '    Problem(int k) : t("p"), n(k) {}\n'
            '};\n'
            'int work(int k) {\n'
            '    Tracker local("w");\n'
            '    if (k % 3 == 0) throw Problem(k);\n'
            '    if (k % 3 == 1) throw out_of_range("r");\n'
            '    return k;\n'
            '}\n'
            'int main() {\n'
            '    int sum = 0;\n'
            '    for (int k = 0; k < 9; ++k) {\n'
            '        try { sum += work(k); }\n'
            '        catch (const Problem &p) { sum += p.n * 100; }\n'
            '        catch (const out_of_range &e) { sum += 1000; }\n'
            '    }\n'
            '    vector<int> v(3);\n'
            '    try { v.at(9) = 1; } catch (const out_of_range &) { cout << "at\\n"; }\n'
            '    try { string s = "abc"; cout << s.substr(10) << "\\n"; } catch (const exception &e) { cout << "substr\\n"; }\n'
            '    try { cout << stoi("zz") << "\\n"; } catch (const invalid_argument &) { cout << "stoi\\n"; }\n'
            '    cout << sum << " live " << Tracker::live << "\\n";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'at\nsubstr\nstoi\n3915 live 0\n')

    def test_a_rethrow_after_a_catch_inside_the_handler(self) -> None:
        "`throw;` after a try inside the handler caught something else puts the handler's own exception back in flight."
        printed = _built_and_run(
            "// `throw;` after a try inside the handler caught something else puts the handler's own exception back in flight.\n"
            '#include <stdio.h>\n'
            'int risky(int k) { if (k > 2) throw (int)k; if (k == 2) throw 2.5; return k; }\n'
            'int main() {\n'
            '    for (int k = 0; k < 5; ++k) {\n'
            '        try {\n'
            '            try { printf("%d\\n", risky(k)); }\n'
            '            catch (int n) { try { risky(2); } catch (double d) { printf("d %.1f\\n", d); } printf("again %d\\n", n); throw; }\n'
            '        }\n'
            '        catch (int n) { printf("int %d\\n", n); }\n'
            '        catch (double d) { printf("double %.1f\\n", d); }\n'
            '    }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '0\n1\ndouble 2.5\nd 2.5\nagain 3\nint 3\nd 2.5\nagain 4\nint 4\n')

    def test_text_ahead_of_a_call_that_throws(self) -> None:
        '`cout << "c " << f()` writes `c ` before f runs, and before f throws.'
        printed = _built_and_run(
            '// `cout << "c " << f()` writes `c ` before f runs, and before f throws.\n'
            '#include <iostream>\n'
            '#include <stdexcept>\n'
            'using namespace std;\n'
            'int noisy(int k) { cout << "[call " << k << "]"; if (k > 5) throw runtime_error("big"); return k * 2; }\n'
            'int main() {\n'
            '    cout << "a " << noisy(1) << " b " << noisy(2) << "\\n";\n'
            '    try { cout << "c " << noisy(9) << "\\n"; } catch (const exception &e) { cout << "caught " << e.what() << "\\n"; }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'a [call 1]2 b [call 2]4\nc [call 9]caught big\n')

    def test_an_inserter_that_throws(self) -> None:
        "An `operator<<` of the program's own that leaves with an exception: the chain stops there and the handler runs."
        printed = _built_and_run(
            "// An `operator<<` of the program's own that leaves with an exception: the chain stops there and the handler runs.\n"
            '#include <iostream>\n'
            '#include <sstream>\n'
            '#include <vector>\n'
            '#include <string>\n'
            '#include <stdexcept>\n'
            'using namespace std;\n'
            'struct Box { vector<int> v; int get(int i) const { return v.at(i); } };\n'
            'ostream &operator<<(ostream &os, const Box &b) {\n'
            '    return os << "[" << b.get(0) << "," << b.get(1) << "]";\n'
            '}\n'
            'int loud(int k) { cout << "<" << k << ">"; if (k < 0) throw invalid_argument("neg"); return k; }\n'
            'int main() {\n'
            '    Box b; b.v.push_back(4); b.v.push_back(5);\n'
            '    cout << "box " << b << " end\\n";\n'
            '    Box c; c.v.push_back(1);\n'
            '    try { cout << "short " << c << "\\n"; } catch (const out_of_range &) { cout << "|range\\n"; }\n'
            '    ostringstream os;\n'
            '    try { os << "x=" << loud(3) << " y=" << loud(-1) << " z"; } catch (const invalid_argument &e) { cout << "\\n" << e.what() << " " << os.str() << "\\n"; }\n'
            '    int bits = 1;\n'
            '    int r = bits << loud(2) << 1;\n'
            '    cout << "\\n" << r << " " << (1 << 3) << " " << loud(1) + loud(2) << "\\n";\n'
            '    cerr << "";\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, 'box [4,5] end\nshort [1,|range\n<3><-1>\nneg x=3 y=\n<2>\n8 8 <1><2>3\n')

    def test_a_value_returned_through_a_reference_that_threw(self) -> None:
        '`int get(int i) const { return v.at(i); }` when `at` throws: nothing is read through what it handed back.'
        printed = _built_and_run(
            '// `int get(int i) const { return v.at(i); }` when `at` throws: nothing is read through what it handed back.\n'
            '#include <iostream>\n'
            '#include <vector>\n'
            '#include <stdexcept>\n'
            'using namespace std;\n'
            'struct Box { vector<int> v; int get(int i) const { return v.at(i); } };\n'
            'int first(const vector<int> &v) { return v.at(0); }\n'
            'int main() {\n'
            '    Box b; b.v.push_back(4);\n'
            '    cout << b.get(0) << "\\n";\n'
            '    try { int x = b.get(3); cout << x << "\\n"; } catch (const out_of_range &) { cout << "range\\n"; }\n'
            '    vector<int> e;\n'
            '    try { int y = first(e); cout << y << "\\n"; } catch (const out_of_range &) { cout << "empty\\n"; }\n'
            '    return 0;\n'
            '}\n'
        )
        if printed is not None:
            self.assertEqual(printed, '4\nrange\nempty\n')

