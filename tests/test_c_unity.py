"""Several .c files compiled together, because there is no linker.

py2bin writes the binary itself and never links, so every function a program
calls must have its body in the translation unit being compiled. A project
split across `main.c` and `util.c` was therefore refused however correct it
was. Joining the files is how a single translation unit has always been got
out of several - a unity build - and it needs nothing that was not already
here.
"""

from __future__ import annotations

import platform
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from py2bin.c_frontend import CCompileError
from py2bin.c_native import _where_it_was_written, compile_c_native, unity_source


_MAIN = '#include <stdio.h>\n#include "mathy.h"\nint main(void) {\n    printf("%d\\n", square(7));\n    return 0;\n}\n'
_MATHY = '#include "mathy.h"\nint square(int n) { return n * n; }\n'
_HEADER = "#ifndef MATHY_H\n#define MATHY_H\nint square(int n);\n#endif\n"


class UnitySource(unittest.TestCase):
    def _project(self, root: Path) -> "tuple[Path, Path]":
        (root / "mathy.h").write_text(_HEADER, encoding="utf-8")
        main = root / "main.c"
        main.write_text(_MAIN, encoding="utf-8")
        mathy = root / "mathy.c"
        mathy.write_text(_MATHY, encoding="utf-8")
        return main, mathy

    def test_every_file_is_present_and_findable_afterwards(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            main, mathy = self._project(Path(scratch))
            joined, spans = unity_source((main, mathy))
            self.assertIn("int main(void)", joined)
            self.assertIn("int square(int n) { return n * n; }", joined)
            # The first file starts at line 1 and the second after it.
            self.assertEqual(spans[0], (1, main))
            self.assertEqual(spans[1][1], mathy)
            self.assertEqual(spans[1][0], _MAIN.count("\n") + 1)

    def test_a_line_maps_back_to_the_file_it_was_written_in(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            main, mathy = self._project(Path(scratch))
            _joined, spans = unity_source((main, mathy))
            self.assertEqual(_where_it_was_written(spans, 1), (main, 1))
            self.assertEqual(_where_it_was_written(spans, 3), (main, 3))
            start = spans[1][0]
            self.assertEqual(_where_it_was_written(spans, start), (mathy, 1))
            self.assertEqual(_where_it_was_written(spans, start + 1), (mathy, 2))

    def test_a_file_without_a_trailing_newline_does_not_glue(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            first = root / "a.c"
            first.write_text("int a(void) { return 1; }", encoding="utf-8")
            second = root / "b.c"
            second.write_text("int b(void) { return 2; }\n", encoding="utf-8")
            joined, spans = unity_source((first, second))
            self.assertIn("}\nint b", joined)
            self.assertEqual(_where_it_was_written(spans, 2), (second, 1))


class BuildingAProject(unittest.TestCase):
    def test_two_files_and_a_header_compile_and_run(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "mathy.h").write_text(_HEADER, encoding="utf-8")
            main = root / "main.c"
            main.write_text(_MAIN, encoding="utf-8")
            mathy = root / "mathy.c"
            mathy.write_text(_MATHY, encoding="utf-8")
            result = compile_c_native(
                main,
                root / "app",
                extra_sources=(mathy,),
                include_dirs=(str(root),),
            )
            self.assertTrue(result.artifact.is_file())

    def test_the_diagnostic_names_the_file_the_mistake_is_in(self) -> None:
        """The reason the mapping exists at all.

        Without it an error in the second file reports a line number that
        exists in no file the user wrote, which is worse than no location.
        """

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "mathy.h").write_text(_HEADER, encoding="utf-8")
            main = root / "main.c"
            main.write_text(_MAIN, encoding="utf-8")
            mathy = root / "mathy.c"
            mathy.write_text(
                '#include "mathy.h"\nint square(int n) { return nope; }\n',
                encoding="utf-8",
            )
            with self.assertRaises(CCompileError) as caught:
                compile_c_native(
                    main,
                    root / "app",
                    extra_sources=(mathy,),
                    include_dirs=(str(root),),
                )
            self.assertEqual(caught.exception.filename, str(mathy))
            self.assertEqual(caught.exception.line, 2)

    def test_a_missing_source_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            main = root / "main.c"
            main.write_text("int main(void) { return 0; }\n", encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                compile_c_native(
                    main, root / "app", extra_sources=(root / "absent.c",)
                )


class StaticsKeptApart(unittest.TestCase):
    """Two files may each keep a `static` of the same name to themselves."""

    _MAIN = '#include <stdio.h>\n#include "shared.h"\nstatic int helper(int x) { return x + 1; }\nstatic int count = 10;\nstatic const char *name = "main { helper }";\nstatic int (*pick)(int) = helper;\nint main(void) {\n    struct item it = { .helper = 5, .count = 7 };\n    count += helper(1);\n    printf("%s %d %d %d %d %d\\n", name, count, pick(4), area(2, 3), total(&it), it.helper);\n    return 0;\n}\n'
    _UTIL = '#include "shared.h"\nstatic int helper(int x) { return x * 100; }\nstatic int count;\nstatic const char *name = "util";\nint area(int w, int h) { count++; return helper(w * h) + count + (name[0] == \'u\'); }\nint total(const struct item *it) { int helper2 = it->helper; return helper(helper2) + it->count; }\n'
    _SHARED = '#ifndef SHARED_H\n#define SHARED_H\nstruct item { int helper; int count; };\nint area(int w, int h);\nint total(const struct item *it);\n#endif\n'

    def _project(self, root: Path) -> "tuple[Path, Path]":
        (root / "shared.h").write_text(self._SHARED, encoding="utf-8")
        main = root / "main.c"
        main.write_text(self._MAIN, encoding="utf-8")
        util = root / "util.c"
        util.write_text(self._UTIL, encoding="utf-8")
        return main, util

    def test_each_file_calls_its_own(self) -> None:
        # What clang prints for the two files compiled apart and linked.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            main, util = self._project(root)
            result = compile_c_native(
                main, root / "app", extra_sources=(util,),
                include_dirs=(str(root),), target="darwin-arm64",
            )
            self.assertTrue(result.artifact.is_file())
            if sys.platform != "darwin" or platform.machine() != "arm64":
                return
            ran = subprocess.run([str(result.artifact)], capture_output=True, text=True)
            self.assertEqual(ran.stdout, "main { helper } 12 5 602 507 5\n")

    def test_a_member_and_a_literal_keep_their_spelling(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            main, util = self._project(Path(scratch))
            joined, _spans = unity_source((main, util))
            # The struct's member comes from a header both files share.
            self.assertIn("it.helper", joined)
            self.assertIn("it->helper", joined)
            self.assertIn(".helper = 5", joined)
            self.assertIn('"main { helper }"', joined)
            self.assertIn("helper__py2bin_file1(1)", joined)
            self.assertIn("helper__py2bin_file2(w * h)", joined)

    def test_a_name_only_one_file_has_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            first = root / "a.c"
            first.write_text("static int only_here(void) { return 1; }\nint a(void) { return only_here(); }\n", encoding="utf-8")
            second = root / "b.c"
            second.write_text("int b(void) { return 2; }\n", encoding="utf-8")
            joined, _spans = unity_source((first, second))
            self.assertNotIn("__py2bin_file", joined)

    def test_a_static_meets_another_files_function_of_that_name(self) -> None:
        # One file's private `log` and another's public one: the private one
        # is respelled, and the public one keeps the name callers know.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            first = root / "a.c"
            first.write_text("static int log(int n) { return n + 1; }\nint a(void) { return log(1); }\n", encoding="utf-8")
            second = root / "b.c"
            second.write_text("int log(int n) { return n * 2; }\n", encoding="utf-8")
            joined, _spans = unity_source((first, second))
            self.assertIn("static int log__py2bin_file1(int n)", joined)
            self.assertIn("int log(int n) { return n * 2; }", joined)


class CppStaticsKeptApart(unittest.TestCase):
    """The same for C++ sources, which are joined before they are translated."""

    _FILES = {'main.cpp': '// Three files that each keep a `static helper` to themselves, and two a `label` and a `count`.\n#include <iostream>\n#include <string>\nint area(int w, int h);\nstd::string third();\nstatic int helper(int x) { return x + 1; }\nstatic std::string label(int n) { return "main" + std::to_string(n); }\nstatic int count = 10;\nint main() { count += helper(1); std::cout << label(count) << " " << area(2, 3) << " " << third() << "\\n"; return 0; }\n', 'util.cpp': 'static int helper(int x) { return x * 100; }\nint area(int w, int h) { return helper(w * h); }\n', 'third.cpp': '#include <string>\nnamespace { int hidden = 3; }\nstatic std::string label(int n) { return "third" + std::to_string(n); }\nstatic int helper(int a, int b) { return a - b; }\nstatic int helper(double d) { return (int)(d * 2); }\nstruct Holder { int helper; static int count; };\nint Holder::count = 4;\nstd::string third() { Holder h; h.helper = 2; return label(helper(9, 4) + helper(1.5) + h.helper + Holder::count + hidden); }\n'}

    def test_three_files_each_call_their_own(self) -> None:
        # What clang++ prints for the three compiled apart and linked.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name, text in self._FILES.items():
                (root / name).write_text(text, encoding="utf-8")
            result = compile_c_native(
                root / "main.cpp", root / "app",
                extra_sources=(root / "util.cpp", root / "third.cpp"),
                target="darwin-arm64",
            )
            self.assertTrue(result.artifact.is_file())
            if sys.platform != "darwin" or platform.machine() != "arm64":
                return
            ran = subprocess.run([str(result.artifact)], capture_output=True, text=True)
            self.assertEqual(ran.stdout, "main12 600 third17\n")

    def test_what_names_its_owner_keeps_its_spelling(self) -> None:
        from py2bin.c_statics import statics_kept_apart

        first, second = statics_kept_apart([
            "static int helper(int x) { return x + 1; }\n"
            "static bool operator<(A a, A b);\n"
            "int main() { return helper(1) + ns::helper(2) + o.helper; }\n",
            "static int helper(int x) { return 2; }\n"
            "static bool operator<(B a, B b);\n"
            "class K { int helper; };\n",
        ])
        self.assertIn("helper__py2bin_file1(1) + ns::helper(2) + o.helper", first)
        self.assertIn("static bool operator<(A a, A b);", first)
        self.assertIn("static int helper__py2bin_file2(int x)", second)
        self.assertIn("class K { int helper; };", second)


if __name__ == "__main__":
    unittest.main()
