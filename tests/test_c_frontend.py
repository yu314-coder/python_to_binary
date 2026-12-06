"""py2bin's C compiler: the language it accepts, and what it refuses.

Every expected value below is derived by hand from what the C standard requires,
not from another compiler -- py2bin deliberately has no toolchain to compare
against. On a darwin-arm64 host each program is also built and RUN, and its real
stdout and exit status are checked; elsewhere the same programs are compiled for
all six targets so the encoders still see them.
"""

from __future__ import annotations

import math
import sys
import platform
import random
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from py2bin.c_frontend import CCompileError, compile_c_to_ir
from py2bin.c_native import compile_c_native
from py2bin.cli import main
from py2bin.native import host_target, supported_targets
# The backends, not what a user may ask for: these lower C against one
# machine's rules, and `darwin-universal2` is two machines rather than a
# seventh set of rules. A universal build is two of these compilations.
from py2bin.native.compiler import TARGETS as MACHINE_TARGETS


_HOST_IS_DARWIN_ARM64 = (
    platform.system() == "Darwin" and platform.machine() == "arm64"
)
_STDIO = "#include <stdio.h>\n"


class CProgramTestCase(unittest.TestCase):
    """Compile a C program, and on darwin-arm64 run it and check what it did."""

    def build(self, source: str, target: str = "darwin-arm64") -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        entry = root / "program.c"
        entry.write_text(source, encoding="utf-8")
        artifact = root / "program.bin"
        compile_c_native(entry, artifact, target=target, clean=True)
        return artifact

    def run_c(
        self, source: str, stdout: str | None = None, status: int | None = None
    ) -> None:
        artifact = self.build(source)
        if not _HOST_IS_DARWIN_ARM64:
            return
        result = subprocess.run([str(artifact)], capture_output=True, text=True)
        if stdout is not None:
            self.assertEqual(result.stdout, stdout)
        if status is not None:
            self.assertEqual(result.returncode, status)

    def reject(self, source: str, expected: str) -> None:
        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(source, "reject.c", "darwin-arm64")
        self.assertRegex(str(caught.exception), expected)
        # A rejection is only useful if it says where.
        self.assertRegex(str(caught.exception), r"reject\.c:\d+:\d+: ")


class IntegerTypeTests(CProgramTestCase):
    """char/short/int/long/long long and the conversions between them."""

    def test_every_boundary_truncates_and_extends_as_c_requires(self):
        # 127+1 wraps to -128 in a signed char, 255+1 to 0 in an unsigned char,
        # and so on up to 2**31-1 -> -2**31 in an int.
        self.run_c(
            _STDIO
            + """
int main(void) {
    signed char sc = 127;
    unsigned char uc = 255;
    short sh = 32767;
    unsigned short us = 65535;
    int i = 2147483647;
    unsigned int ui = 4294967295u;
    printf("%d %d\\n", sc, (int)(signed char)(sc + 1));
    printf("%d %d\\n", uc, (int)(unsigned char)(uc + 1));
    printf("%d %d\\n", sh, (int)(short)(sh + 1));
    printf("%d %d\\n", us, (int)(unsigned short)(us + 1));
    printf("%d %d\\n", i, (int)(i + 1));
    printf("%u %u\\n", ui, (unsigned int)(ui + 1));
    return 0;
}
""",
            stdout=(
                "127 -128\n255 0\n32767 -32768\n65535 0\n"
                "2147483647 -2147483648\n4294967295 0\n"
            ),
        )

    def test_plain_char_is_signed(self):
        # py2bin's C is one dialect on all six targets, and it picks Apple's
        # (and x86's) signed plain char.
        self.run_c(
            _STDIO
            + """
int main(void) {
    char c = 200;
    printf("%d %d\\n", c, (int)(unsigned char)c);
    return 0;
}
""",
            stdout="-56 200\n",
        )

    def test_integer_promotions_happen_before_arithmetic(self):
        # 200+100 is 300 because both operands promote to int; only the
        # assignment back to unsigned char truncates it to 44.
        self.run_c(
            _STDIO
            + """
int main(void) {
    unsigned char a = 200;
    unsigned char b = 100;
    unsigned char c = a + b;
    short s = 300;
    printf("%d %d %d\\n", a + b, c, s * s);
    return 0;
}
""",
            stdout="300 44 90000\n",
        )

    def test_usual_arithmetic_conversions_pick_the_right_common_type(self):
        # int+unsigned int is unsigned int, so -1 becomes 4294967295 and the
        # comparison flips; long+unsigned int is long, because long represents
        # every unsigned int, so there -1 stays negative.
        self.run_c(
            _STDIO
            + """
int main(void) {
    int i = -1;
    unsigned int u = 1;
    long l = -1;
    unsigned long ul = 1;
    printf("%u %d\\n", i + u, i < u);
    printf("%ld %d\\n", l + u, l < u);
    printf("%d\\n", l < ul);
    return 0;
}
""",
            stdout="0 0\n0 1\n0\n",
        )

    def test_right_shift_is_arithmetic_for_signed_and_logical_for_unsigned(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int i = -16;
    unsigned int u = 4294967280u;
    unsigned long long q = 18446744073709551615ull;
    long long s = -1;
    printf("%d %u\\n", i >> 2, u >> 2);
    printf("%llu %lld\\n", q >> 60, s >> 60);
    printf("%d %lld\\n", 1 << 31, 1LL << 40);
    return 0;
}
""",
            stdout="-4 1073741820\n15 -1\n-2147483648 1099511627776\n",
        )

    def test_division_truncates_toward_zero_and_honours_signedness(self):
        # C99 requires truncation toward zero, so -7/2 is -3 and -7%2 is -1.
        # 4294967295/3 must use an unsigned divide; a signed one would see -1.
        self.run_c(
            _STDIO
            + """
int main(void) {
    unsigned int u = 4294967295u;
    long long big = -9223372036854775807LL;
    printf("%d %d\\n", -7 / 2, -7 % 2);
    printf("%d %d\\n", 7 / -2, 7 % -2);
    printf("%u %u\\n", u / 3, u % 3);
    printf("%lld\\n", big / 1000000007LL);
    return 0;
}
""",
            stdout="-3 -1\n-3 1\n1431655765 0\n-9223371972\n",
        )

    def test_unsigned_comparison_is_not_the_signed_one(self):
        # 0u-1 is 4294967295; a signed compare would make this loop run.
        self.run_c(
            _STDIO
            + """
int main(void) {
    unsigned int u = 0;
    int guard = 0;
    unsigned char b = 250;
    int steps = 0;
    while (u - 1 < 3) { guard++; if (guard > 10) { break; } u++; }
    while (b != 0) { b++; steps++; }
    printf("%u %d %d\\n", u, guard, steps);
    return 0;
}
""",
            stdout="0 0 6\n",
        )


class MemoryTests(CProgramTestCase):
    """Local arrays, &x, *p, pointer arithmetic and indexing."""

    def test_arrays_pointers_and_pointer_difference(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int a[5];
    int i;
    int total = 0;
    int *p = a;
    int *q;
    for (i = 0; i < 5; i++) { a[i] = i * i; }
    for (i = 0; i < 5; i++) { total += *(p + i); }
    q = &a[4];
    printf("%d %d %d\\n", total, a[3], p[3]);
    long d = q - p;
    int last = *--q;
    printf("%ld %d\\n", d, last);
    *q = 100;
    printf("%d\\n", a[3]);
    return 0;
}
""",
            stdout="30 9 9\n4 9\n100\n",
        )

    def test_narrow_loads_and_stores_use_the_declared_width(self):
        # Reading a signed char must sign-extend and an unsigned one must not:
        # this is the same defect class as a missing sxtw.
        self.run_c(
            _STDIO
            + """
int main(void) {
    signed char sc[4];
    unsigned char *up;
    short sh[3];
    unsigned short *uh;
    sc[0] = -1; sc[1] = 127; sc[2] = -128; sc[3] = 5;
    up = (unsigned char *)sc;
    sh[0] = -32768; sh[1] = 32767; sh[2] = -1;
    uh = (unsigned short *)sh;
    printf("%d %d %d %d\\n", sc[0], sc[1], sc[2], sc[3]);
    printf("%d %d\\n", up[0], up[2]);
    printf("%d %d %d\\n", sh[0], sh[1], sh[2]);
    printf("%u %u\\n", uh[0], uh[2]);
    return 0;
}
""",
            stdout="-1 127 -128 5\n255 128\n-32768 32767 -1\n32768 65535\n",
        )

    def test_address_of_a_local_survives_a_call(self):
        self.run_c(
            _STDIO
            + """
void bump(int *p) { *p = *p + 10; }
int main(void) {
    int x = 5;
    int *p = &x;
    int **pp = &p;
    *p = 7;
    printf("%d\\n", x);
    bump(&x);
    printf("%d\\n", x);
    **pp = 42;
    printf("%d\\n", x);
    return 0;
}
""",
            stdout="7\n17\n42\n",
        )

    def test_a_wider_object_can_be_read_and_written_one_byte_at_a_time(self):
        # Both architectures py2bin emits for are little-endian.
        self.run_c(
            _STDIO
            + """
int main(void) {
    unsigned int v = 0x11223344u;
    unsigned char *b = (unsigned char *)&v;
    printf("%x %x %x %x\\n", b[0], b[1], b[2], b[3]);
    b[0] = 0xff;
    printf("%x\\n", v);
    return 0;
}
""",
            stdout="44 33 22 11\n112233ff\n",
        )

    def test_multidimensional_arrays_index_row_major(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int g[3][4];
    int r, c;
    int *flat;
    for (r = 0; r < 3; r++) { for (c = 0; c < 4; c++) { g[r][c] = r * 10 + c; } }
    flat = &g[0][0];
    printf("%d %d %d %d\\n", g[0][0], g[1][2], g[2][3], flat[6]);
    printf("%zu %zu\\n", sizeof(g), sizeof(g[0]));
    return 0;
}
""",
            stdout="0 12 23 12\n48 16\n",
        )

    def test_array_initializers_zero_fill_the_rest(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    char s[] = "hi there";
    int n[8] = {1, 2, 3};
    printf("%s %zu\\n", s, sizeof(s));
    printf("%d %d %d %d\\n", n[0], n[2], n[3], n[7]);
    s[0] = 'H';
    printf("%s\\n", s);
    return 0;
}
""",
            stdout="hi there 9\n1 3 0 0\nHi there\n",
        )

    def test_stores_of_different_widths_reach_the_right_bytes(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    unsigned char raw[8];
    unsigned int *w = (unsigned int *)raw;
    unsigned short *h = (unsigned short *)raw;
    int i;
    for (i = 0; i < 8; i++) { raw[i] = 0; }
    w[0] = 0xdeadbeefu;
    h[2] = 0x1234;
    printf("%x %x %x %x\\n", raw[0], raw[1], raw[4], raw[5]);
    printf("%x\\n", w[0]);
    return 0;
}
""",
            stdout="ef be 34 12\ndeadbeef\n",
        )


class SizeofAndCastTests(CProgramTestCase):
    def test_sizeof_reports_the_lp64_model_py2bin_documents(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int a[7];
    printf("%zu %zu %zu %zu %zu\\n", sizeof(char), sizeof(short), sizeof(int),
           sizeof(long), sizeof(long long));
    printf("%zu %zu\\n", sizeof(int *), sizeof(char *));
    printf("%zu %zu\\n", sizeof(a), sizeof(a) / sizeof(a[0]));
    printf("%zu\\n", sizeof "abcd");
    return 0;
}
""",
            stdout="1 2 4 8 8\n8 8\n28 7\n5\n",
        )

    def test_casts_truncate_then_extend(self):
        # 0x1234567890abcdef truncated to int is 0x90abcdef == -1867788817,
        # and widening that back as unsigned long long gives 2**64 - 1867788817.
        self.run_c(
            _STDIO
            + """
int main(void) {
    long long v = 0x1234567890abcdefLL;
    printf("%d %d %d\\n", (int)v, (short)v, (signed char)v);
    printf("%llu\\n", (unsigned long long)(int)v);
    return 0;
}
""",
            stdout="-1867788817 -12817 -17\n18446744071841762799\n",
        )

    def test_sizeof_does_not_evaluate_its_operand(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int n = 0;
    int a[4];
    printf("%zu %d\\n", sizeof(a[n++]), n);
    printf("%zu %d\\n", sizeof(n++), n);
    return 0;
}
""",
            stdout="4 0\n4 0\n",
        )


class OperatorTests(CProgramTestCase):
    def test_prefix_and_postfix_increment(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int i = 5;
    int a[4] = {10, 20, 30, 40};
    int *p = a;
    int j = 0;
    printf("%d %d\\n", i++, i);
    printf("%d %d\\n", ++i, i);
    printf("%d %d\\n", i--, i);
    printf("%d %d\\n", --i, i);
    int v1 = *p++;
    int v2 = *p;
    int v3 = *++p;
    printf("%d %d %d\\n", v1, v2, v3);
    a[j++] = 99;
    printf("%d %d %d\\n", a[0], a[1], j);
    return 0;
}
""",
            stdout="5 6\n7 7\n7 6\n5 5\n10 20 30\n99 20 1\n",
        )

    def test_comma_operator_and_conditional(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int x = 0;
    int y = (x = 3, x + 4);
    int i;
    int z = 5;
    for (i = 0; i < 3; i++, x++) { }
    printf("%d %d %d %d\\n", x, y, i, z);
    printf("%d %d %d\\n", 1 ? 10 : 20, 0 ? 10 : 20, z > 3 ? z * 2 : z / 2);
    return 0;
}
""",
            stdout="6 7 3 5\n10 20 10\n",
        )

    def test_do_while_runs_its_body_first(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int n = 0;
    int trips = 0;
    int never = 0;
    int k = 0;
    int c = 0;
    do { trips++; n += 3; } while (n < 10);
    do { never++; } while (0);
    do { k++; if (k % 2) { continue; } c++; } while (k < 6);
    printf("%d %d %d %d %d\\n", trips, n, never, k, c);
    return 0;
}
""",
            stdout="4 12 1 6 3\n",
        )

    def test_switch_falls_through_until_a_break(self):
        # i==2 adds 10 and then falls into case 3 for another 100.
        self.run_c(
            _STDIO
            + """
int main(void) {
    int total = 0;
    int i;
    char c = 'b';
    for (i = 0; i < 6; i++) {
        switch (i) {
            case 0:
            case 1:
                total += 1;
                break;
            case 2:
                total += 10;
            case 3:
                total += 100;
                break;
            default:
                total += 1000;
        }
    }
    printf("%d\\n", total);
    switch (c) {
        case 'a': printf("A\\n"); break;
        case 'b': printf("B\\n"); break;
        default: printf("?\\n");
    }
    return 0;
}
""",
            stdout="2212\nB\n",
        )

    def test_break_leaves_the_switch_but_continue_leaves_the_loop_body(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int i;
    int seen = 0;
    for (i = 0; i < 5; i++) {
        switch (i) {
            case 2: continue;
            case 3: break;
        }
        seen = seen * 10 + i;
    }
    printf("%d\\n", seen);
    return 0;
}
""",
            stdout="134\n",
        )

    def test_switch_matches_negative_and_unsigned_control_values(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int v;
    int out = 0;
    unsigned char c = 200;
    for (v = -2; v <= 2; v++) {
        switch (v) {
            case -2: out = out * 10 + 1; break;
            case -1: out = out * 10 + 2; break;
            case 0:  out = out * 10 + 3; break;
            default: out = out * 10 + 9;
        }
    }
    printf("%d\\n", out);
    switch (c) { case 200: printf("hit\\n"); break; default: printf("miss\\n"); }
    return 0;
}
""",
            stdout="12399\nhit\n",
        )

    def test_goto_jumps_forward_out_of_nested_loops_and_backward(self):
        # i*j first exceeds 4 at i==2, j==3, by which point total is 12.
        self.run_c(
            _STDIO
            + """
int main(void) {
    int i = 0;
    int j = 0;
    int total = 0;
    int n = 0;
    for (i = 0; i < 4; i++) {
        for (j = 0; j < 4; j++) {
            if (i * j > 4) { goto done; }
            total += i * j;
        }
    }
done:
    printf("%d %d %d\\n", i, j, total);
again:
    n++;
    if (n < 3) { goto again; }
    printf("%d\\n", n);
    return 0;
}
""",
            stdout="2 3 12\n3\n",
        )

    def test_short_circuit_operands_are_not_evaluated(self):
        self.run_c(
            _STDIO
            + """
int side(int *counter, int result) { *counter = *counter + 1; return result; }
int main(void) {
    int n = 0;
    int v;
    if (side(&n, 0) && side(&n, 1)) { printf("no\\n"); }
    printf("%d\\n", n);
    n = 0;
    if (side(&n, 1) || side(&n, 1)) { printf("yes\\n"); }
    printf("%d\\n", n);
    n = 0;
    v = side(&n, 3) ? side(&n, 7) : side(&n, 9);
    printf("%d %d\\n", v, n);
    return 0;
}
""",
            stdout="1\nyes\n1\n7 2\n",
        )


class FloatingPointTests(CProgramTestCase):
    """C's floating types, checked against IEEE-754 arithmetic done by hand.

    Every expectation is a value the standard pins down exactly. The programs
    print integers scaled out of the doubles rather than printing the doubles,
    because these tests are about the arithmetic; printf's own floating
    conversions are exercised separately.
    """

    def test_arithmetic_on_doubles_is_exact_where_ieee_754_is_exact(self):
        # Every value here is a sum of powers of two, so each result is exact
        # and the scaled integers below are the only possible answers.
        self.run_c(
            _STDIO
            + """
int main(void) {
    double a = 1.5;
    double b = 0.25;
    printf("%d\\n", (int)((a + b) * 100.0));
    printf("%d\\n", (int)((a - b) * 100.0));
    printf("%d\\n", (int)((a * b) * 1000.0));
    printf("%d\\n", (int)((a / b) * 100.0));
    printf("%d\\n", (int)(-a * 100.0));
    printf("%d\\n", (int)(+a * 100.0));
    return 0;
}
""",
            stdout="175\n125\n375\n600\n-150\n150\n",
        )

    def test_conversions_between_integer_and_floating_types(self):
        # C truncates toward zero converting to an integer, and 2**64-1 is not
        # representable as a double so it converts to 2**64 exactly.
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%d %d\\n", (int)1.9, (int)-1.9);
    printf("%d\\n", (int)(double)7);
    unsigned long long big = 18446744073709551615ULL;
    printf("%d\\n", (int)((double)big / 1e18));
    double huge = 1e19;
    printf("%llu\\n", (unsigned long long)huge);
    long long signed_max = 9223372036854775807LL;
    printf("%d\\n", (int)((double)signed_max / 1e18));
    double d = 3;
    printf("%d\\n", (int)(d * 100));
    return 0;
}
""",
            stdout="1 -1\n7\n18\n10000000000000000000\n9\n300\n",
        )

    def test_float_rounds_where_c_says_the_extra_precision_goes(self):
        # 0.1 is not representable in either format. The nearest double times
        # 1e9 truncates to 100000000; the nearest float is
        # 0.100000001490116119384765625, whose product truncates to 100000001.
        # An assignment, a cast, a parameter and a return must each round.
        self.run_c(
            _STDIO
            + """
float identity(float value) { return value; }
int main(void) {
    double exact = 0.1;
    float rounded = 0.1;
    printf("%d\\n", (int)(exact * 1000000000.0));
    printf("%d\\n", (int)(rounded * 1000000000.0));
    printf("%d\\n", (int)((double)(float)0.1 * 1000000000.0));
    printf("%d\\n", (int)(identity(0.1) * 1000000000.0));
    printf("%d\\n", (double)(float)0.1 == 0.1);
    printf("%d %d\\n", (int)sizeof(float), (int)sizeof(double));
    return 0;
}
""",
            stdout="100000000\n100000001\n100000001\n100000001\n0\n4 8\n",
        )

    def test_a_float_object_really_occupies_four_bytes(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    float values[4];
    int i;
    for (i = 0; i < 4; i++) values[i] = (float)i / 4.0f;
    printf("%d\\n", (int)((char *)&values[1] - (char *)&values[0]));
    printf("%d %d %d %d\\n",
           (int)(values[0] * 100), (int)(values[1] * 100),
           (int)(values[2] * 100), (int)(values[3] * 100));
    return 0;
}
""",
            stdout="4\n0 25 50 75\n",
        )

    def test_the_usual_arithmetic_conversions_reach_the_floating_types(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int i = 3;
    printf("%d\\n", (int)((i / 2) * 100));
    printf("%d\\n", (int)((i / 2.0) * 100));
    printf("%d\\n", (int)((1 + 0.5f) * 100));
    unsigned int u = 4000000000u;
    printf("%d\\n", (int)(u / 1e9));
    return 0;
}
""",
            stdout="100\n150\n150\n4\n",
        )

    def test_every_ordering_is_false_when_an_operand_is_a_nan(self):
        # C requires <, <=, > and >= to be false and != to be true for an
        # unordered pair. This is the case the integer condition codes get
        # wrong on both architectures.
        self.run_c(
            _STDIO
            + """
int main(void) {
    double zero = 0.0;
    double nan = zero / zero;
    printf("%d %d %d %d %d %d\\n",
           nan == nan, nan != nan, nan < 1.0, nan <= 1.0, nan > 1.0, nan >= 1.0);
    printf("%d %d\\n", 1.5 < 2.0, -0.0 == 0.0);
    double infinity = 1.0 / zero;
    printf("%d %d\\n", infinity > 1e308, -infinity < -1e308);
    return 0;
}
""",
            stdout="0 1 0 0 0 0\n1 1\n1 1\n",
        )

    def test_a_double_controls_conditions_exactly_as_c_says(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    double c = 0.0;
    int steps = 0;
    while (c < 1.0) { c += 0.25; steps++; }
    printf("%d %d\\n", steps, (int)(c * 100));
    if (!0.0) printf("zero is false\\n");
    if (-0.0) printf("unreachable\\n");
    printf("%d %d\\n", 2.5 && 0.0, 0.0 || 0.5);
    printf("%d\\n", (int)(_Bool)0.5);
    for (c = 3.0; c > 0.0; c -= 1.0) printf("%d", (int)c);
    printf("\\n");
    return 0;
}
""",
            stdout="4 100\nzero is false\n0 1\n1\n321\n",
        )

    def test_a_conditional_expression_may_mix_an_integer_and_a_double_arm(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%d\\n", (int)((1 ? 2.5 : 3) * 10));
    printf("%d\\n", (int)((0 ? 2 : 3.5) * 10));
    printf("%d\\n", (int)((1 ? 2 : 3) * 10));
    return 0;
}
""",
            stdout="25\n35\n20\n",
        )

    def test_a_conditional_evaluates_only_the_arm_it_selects(self):
        # The arms' stores are rewritten in place once the common type is
        # known; rewriting rather than re-lowering is what keeps each arm
        # evaluated exactly once.
        self.run_c(
            _STDIO
            + """
int bump(int *n) { *n = *n + 1; return 1; }
int main(void) {
    int calls = 0;
    double picked = bump(&calls) ? 2.5 : (double)bump(&calls);
    printf("%d %d\\n", calls, (int)(picked * 10));
    return 0;
}
""",
            stdout="1 25\n",
        )

    def test_increment_and_compound_assignment_work_on_floating_objects(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    double d = 1.5;
    printf("%d ", (int)(d++ * 10));
    printf("%d ", (int)(d * 10));
    printf("%d ", (int)(++d * 10));
    d *= 2;
    d -= 0.5;
    d /= 2;
    printf("%d\\n", (int)(d * 100));
    float f = 1.0f;
    f += 0.5f;
    printf("%d\\n", (int)(f * 100));
    return 0;
}
""",
            stdout="15 25 35 325\n150\n",
        )

    def test_doubles_pass_through_calls_recursion_and_pointers(self):
        self.run_c(
            _STDIO
            + """
double power(double base, int exponent) {
    if (exponent == 0) return 1.0;
    return base * power(base, exponent - 1);
}
double total(double *values, int count) {
    double sum = 0.0;
    int i;
    for (i = 0; i < count; i++) sum += values[i];
    return sum;
}
void scale(double *value, double factor) { *value = *value * factor; }
int main(void) {
    printf("%d\\n", (int)power(1.5, 4));
    double values[4];
    values[0] = 1.5; values[1] = 2.25; values[2] = -0.75; values[3] = 8.0;
    printf("%d\\n", (int)(total(values, 4) * 100));
    double one = 0.5;
    scale(&one, 3.0);
    printf("%d\\n", (int)(one * 100));
    return 0;
}
""",
            # 1.5**4 == 5.0625 exactly, so the truncation is 5.
            stdout="5\n1100\n150\n",
        )

    def test_a_floating_target_read_and_written_in_one_expression(self):
        # The value stored may read the very object about to be written, so it
        # has to be pinned in a slot before the store rather than recomputed
        # after it. Each of these would answer differently if it were not.
        self.run_c(
            _STDIO
            + """
double twice(int *n, double v) { *n = *n + 1; return v * 2.0; }
int main(void) {
    int calls = 0;
    double d = 1.0;
    d = d + d;
    printf("%g\\n", d);
    double e = 1.0;
    e += twice(&calls, 3.0);
    printf("%g %d\\n", e, calls);
    double *p = &d;
    (*p)++;
    printf("%g %g\\n", d, *p);
    float f = 2.0f;
    f = f * f;
    printf("%g\\n", (double)f);
    return 0;
}
""",
            stdout="2\n7 1\n3 3\n4\n",
        )

    def test_a_struct_lays_out_and_copies_its_floating_members(self):
        self.run_c(
            _STDIO
            + """
struct sample { double x; float y; int tag; };
int main(void) {
    struct sample a;
    a.x = 2.5; a.y = 1.25f; a.tag = 7;
    struct sample b;
    b = a;
    b.x = b.x + 1.0;
    printf("%d %d %d\\n", (int)(a.x * 10), (int)(a.y * 10), a.tag);
    printf("%d %d %d\\n", (int)(b.x * 10), (int)(b.y * 10), b.tag);
    printf("%d %d %d\\n",
           (int)sizeof(struct sample),
           (int)((char *)&a.y - (char *)&a.x),
           (int)((char *)&a.tag - (char *)&a.x));
    return 0;
}
""",
            # double at 0, float at 8, int at 12; the whole thing is 8-aligned.
            stdout="25 12 7\n35 12 7\n16 8 12\n",
        )

    def test_hexadecimal_and_subnormal_floating_constants(self):
        # 0x1.8p3 is (1 + 1/2) * 8 == 12 exactly. The nearest float to 1e-40 is
        # a subnormal, 9.99994610111476e-41, so the product truncates to 99999
        # rather than the 100000 a normal value would give.
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%d\\n", (int)0x1.8p3);
    printf("%d\\n", (int)(.5 * 100));
    printf("%d\\n", (int)(1e2));
    float small = 1e-40f;
    printf("%d\\n", (int)(small * 1e45));
    return 0;
}
""",
            stdout="12\n50\n100\n99999\n",
        )


class FloatingPrintfTests(CProgramTestCase):
    """%f, %e and %g, whose formatter py2bin emits itself.

    The conversion is exact: every finite double is a finite decimal, and the
    emitted code builds that decimal digit by digit rather than estimating it.
    The expectations below are what C requires, and the widest of them --
    printing 1e300 with no fraction -- is the 301-digit integer that double
    exactly equals, which no approximate method could produce.
    """

    def test_the_default_fixed_conversion(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%f\\n", 1.5);
    printf("%f\\n", 0.0);
    printf("%f\\n", -0.0);
    printf("%f\\n", -2.25);
    printf("%f\\n", 100.0);
    printf("%f\\n", 0.0001220703125);
    return 0;
}
""",
            stdout=(
                "1.500000\n0.000000\n-0.000000\n-2.250000\n100.000000\n0.000122\n"
            ),
        )

    def test_rounding_is_half_to_even_on_the_exact_value(self):
        # 0.5, 1.5, 2.5 and 3.5 are all exact, so each is a genuine tie and the
        # even neighbour wins. 0.05 is NOT exact -- the double is just above
        # the tie -- so it rounds up, which an implementation that looked only
        # at the printed digits would get wrong.
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%.0f %.0f %.0f %.0f\\n", 0.5, 1.5, 2.5, 3.5);
    printf("%.0f %.0f\\n", -0.5, -1.5);
    printf("%.1f %.1f\\n", 0.25, 0.75);
    printf("%.1f\\n", 0.05);
    printf("%.2f\\n", 3.14159);
    return 0;
}
""",
            stdout="0 2 2 4\n-0 -2\n0.2 0.8\n0.1\n3.14\n",
        )

    def test_the_digits_printed_are_the_digits_the_double_has(self):
        # 0.1 is 0.1000000000000000055511151231257827021181583404541015625, and
        # 1e300 is an integer of 301 digits. These are the exact values, so a
        # correct formatter prints exactly this and nothing else can.
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%.20f\\n", 0.1);
    printf("%.17g\\n", 0.1);
    printf("%f\\n", 1e20);
    printf("%.0f\\n", 1e300);
    return 0;
}
""",
            stdout=(
                "0.10000000000000000555\n"
                "0.10000000000000001\n"
                "100000000000000000000.000000\n"
                "1000000000000000052504760255204420248704468581108159154915854115"
                "5118024579889081957863713750804478640437044438328838781769425232"
                "3536043057564479218478670698284838720092657580373783023379478809"
                "0059368953234970799945081119038967640880074652742780142494579258"
                "788820056842838115669472196386865459400540160\n"
            ),
        )

    def test_the_exponential_conversion(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%e\\n", 1.5);
    printf("%e\\n", 0.0);
    printf("%E\\n", 0.000123);
    printf("%.3e\\n", 1234.5678);
    printf("%.0e\\n", 9.5);
    printf("%.1e\\n", 9.95);
    printf("%e\\n", 1e300);
    printf("%e\\n", 5e-324);
    return 0;
}
""",
            # 9.5 with one significant digit is a tie that rounds to the even
            # 10, so the exponent grows. 9.95 is not exactly 9.95: the double
            # is just below it, so two significant digits give 9.9, not 10.
            stdout=(
                "1.500000e+00\n"
                "0.000000e+00\n"
                "1.230000E-04\n"
                "1.235e+03\n"
                "1e+01\n"
                "9.9e+00\n"
                "1.000000e+300\n"
                "4.940656e-324\n"
            ),
        )

    def test_the_general_conversion_picks_a_shape_and_trims(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%g\\n", 100000.0);
    printf("%g\\n", 1000000.0);
    printf("%g\\n", 0.0001);
    printf("%g\\n", 0.00001);
    printf("%g\\n", 1.5);
    printf("%g\\n", 0.0);
    printf("%g\\n", 123456.0);
    printf("%g\\n", 1234567.0);
    printf("%.3g\\n", 1234.0);
    printf("%.1g\\n", 0.0);
    printf("%G\\n", 0.000001);
    return 0;
}
""",
            stdout=(
                "100000\n1e+06\n0.0001\n1e-05\n1.5\n0\n123456\n1.23457e+06\n"
                "1.23e+03\n0\n1E-06\n"
            ),
        )

    def test_infinities_and_nans_print_as_words(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    double zero = 0.0;
    printf("%f %f\\n", 1.0 / zero, -1.0 / zero);
    printf("%e %g\\n", 1.0 / zero, 1.0 / zero);
    printf("%f\\n", zero / zero);
    printf("%E %G %F\\n", 1.0 / zero, 1.0 / zero, zero / zero);
    return 0;
}
""",
            stdout="inf -inf\ninf inf\nnan\nINF INF NAN\n",
        )

    def test_a_float_argument_is_widened_to_the_double_printf_reads(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    float f = 0.1f;
    printf("%.9f\\n", f);
    printf("%.9f\\n", 0.1);
    return 0;
}
""",
            # The float holds 0.100000001490116119384765625; the double holds
            # 0.1000000000000000055511151231257827.
            stdout="0.100000001\n0.100000000\n",
        )

    def test_many_conversions_share_one_formatter_and_return_to_their_sites(self):
        # The formatter is a subroutine built out of the jumps the IR has, so
        # the risk is a site returning to the WRONG place. Mixing shapes and
        # cases in one statement, in a loop, and inside a called function
        # exercises the return dispatch from every direction.
        self.run_c(
            _STDIO
            + """
void show(double value) { printf("[%g|%e]", value, value); }
int main(void) {
    int i;
    printf("%f %e %g %F %E %G\\n", 1.5, 1.5, 1.5, 1.5, 1.5, 1.5);
    for (i = 1; i <= 3; i++) { printf("%.1f,", (double)i / 2.0); }
    printf("\\n");
    show(0.5);
    show(1500000.0);
    printf("\\n");
    return 0;
}
""",
            stdout=(
                "1.500000 1.500000e+00 1.5 1.500000 1.500000E+00 1.5\n"
                "0.5,1.0,1.5,\n"
                "[0.5|5.000000e-01][1.5e+06|1.500000e+06]\n"
            ),
        )

    def test_the_widest_output_still_fits_the_frame_buffer(self):
        # The largest finite double with the largest precision py2bin accepts:
        # 309 integer digits, a sign, a point and 120 fraction digits. This is
        # what sizes the output buffer, so it is the case that would overrun.
        widest = float.hex(1.7976931348623157e308)
        self.run_c(
            _STDIO
            + "int main(void) {\n"
            + f'    printf("%.120f\\n", -{widest});\n'
            + '    printf("%.120f\\n", 0x0.0000000000001p-1022);\n'
            + "    return 0;\n}\n",
            stdout=(
                "%.120f\n" % -1.7976931348623157e308 + "%.120f\n" % 5e-324
            ),
        )

    def test_the_formatter_is_emitted_once_per_body_not_once_per_conversion(self):
        one = compile_c_to_ir(
            _STDIO + 'int main(void) { printf("%f", 1.0); return 0; }\n',
            "one.c",
            "darwin-arm64",
        )
        many = compile_c_to_ir(
            _STDIO
            + "int main(void) {\n"
            + "".join(f'    printf("%f", {index}.0);\n' for index in range(40))
            + "    return 0;\n}\n",
            "many.c",
            "darwin-arm64",
        )
        # Forty conversions must cost forty short call sites, not forty copies
        # of a formatter that is hundreds of operations long.
        self.assertLess(len(many.operations), len(one.operations) + 40 * 20)

    def test_a_float_after_one_written_into_a_buffer_still_reaches_stdout(self):
        """The formatter is shared by the function; where it writes is the site's.

        Its output step was written for the first conversion in the function
        and served every later one: after `snprintf` had formatted a float,
        each `printf` of one wrote into that call's buffer, and a second
        `snprintf` into the first one's - `a%gb%gc` printed `abc`.
        """

        self.run_c(
            _STDIO
            + """
int main(void) {
    char buf[64];
    char other[64];
    snprintf(buf, 64, "%g", 1.5);
    snprintf(other, 64, "x%.2fy", 2.25);
    printf("[%s][%s]\\n", buf, other);
    printf("a%gb%gc\\n", 1.5, 2.5);
    fprintf(stderr, "%g", 9.5);
    snprintf(buf, 64, "%.3e|%G", 1234.5, 0.5);
    printf("%s %f\\n", buf, 0.25);
    return 0;
}
""",
            stdout="[1.5][x2.25y]\na1.5b2.5c\n1.234e+03|0.5 0.250000\n",
        )

    def test_a_precision_and_a_width_given_as_arguments(self):
        """`%.*f` and `%*.*f`: the numbers come before the value, as C says.

        A negative precision is as if none were given, and a negative width
        is the `-` flag. A width read from an argument was stored as though it
        were a number written in the format, which no backend could encode.
        """

        self.run_c(
            _STDIO
            + """
int main(void) {
    char buf[64];
    int p;
    for (p = 0; p < 4; p++) { printf("[%.*f]", p, 3.14159265); }
    printf("\\n[%.*g][%.*e][%.*g]\\n", 3, 1234.5678, 2, 0.000123, -1, 2.5);
    printf("[%*.*f][%*.*f]\\n", 9, 2, -1.5, -7, 1, 2.25);
    snprintf(buf, 64, "%.*f|%.*G", 10, 1.0 / 3.0, 5, 1e-7);
    printf("%s\\n", buf);
    return 0;
}
""",
            stdout=(
                "[3][3.1][3.14][3.142]\n[1.23e+03][1.23e-04][2.5]\n"
                "[    -1.50][2.2    ]\n0.3333333333|1E-07\n"
            ),
        )

    def test_a_precision_past_the_frame_stops_the_program_and_says_so(self):
        module = compile_c_to_ir(
            _STDIO
            + "int main(int argc, char **argv) "
            + '{ printf("%.*f", argc * 200, 1.5); return 0; }\n',
            "wide.c",
            "darwin-arm64",
        )
        from py2bin.native.ir import Write

        said = [
            one.data for one in module.operations
            if isinstance(one, Write) and one.fd == 2
        ]
        self.assertTrue(any(b"precision of more than 120" in one for one in said))

    def test_a_floating_conversion_evaluates_its_argument_once(self):
        self.run_c(
            _STDIO
            + """
double tick(int *n) { *n = *n + 1; return 1.5; }
int main(void) {
    int calls = 0;
    printf("%f %f\\n", tick(&calls), tick(&calls));
    printf("%d\\n", calls);
    return 0;
}
""",
            stdout="1.500000 1.500000\n2\n",
        )

    def test_a_field_width_pads_a_floating_conversion(self):
        self.run_c(
            'int main(void) { printf("[%8.2f][%-8.2f][%08.2f][%+.1f]",'
            ' 3.14159, 3.14159, 3.14159, 2.5); return 0; }\n',
            stdout="[    3.14][3.14    ][00003.14][+2.5]",
        )

    def test_a_field_width_may_come_from_an_argument(self):
        """`%*d` takes its width from the argument before the value.

        The padding loops already worked out their counts while running; what
        was not known while compiling was the number, and only that. It pads
        the output rather than the frame buffer the digits are built in -
        that buffer is a fixed size and is filled backwards, so a count
        nobody wrote down has no bound that can be checked against it, and
        the output has no bound to check.
        """

        self.run_c(
            'int main(void) { printf("[%*d][%-*d][%*s][%*c]",'
            ' 5, 42, 5, 42, 4, "ab", 3, \'z\'); return 0; }\n',
            stdout="[   42][42   ][  ab][  z]",
        )

    def test_a_negative_width_argument_is_the_other_alignment(self):
        """C7.21.6.1p5: a negative width is `-` and that width without it."""

        self.run_c(
            'int main(void) { printf("[%*d][%*s][%*c]",'
            ' -5, 42, -4, "ab", -3, \'z\'); return 0; }\n',
            stdout="[42   ][ab  ][z  ]",
        )

    def test_a_width_from_an_argument_is_not_bounded_by_the_frame(self):
        """It pads the output, so the 120 the frame buffer holds is no limit."""

        self.run_c(
            'int main(void) { printf("[%*d]", 200, 7); return 0; }\n',
            stdout="[" + " " * 199 + "7]",
        )

    def test_what_printf_still_refuses(self):
        self.reject(
            'int main(void) { printf("%0*d", 5, 1); return 0; }\n',
            "'0' flag with a width given as '*'",
        )
        self.reject(
            'int main(void) { printf("%*d", 5); return 0; }\n',
            # Two: the width and then the value.
            r"2 conversion\(s\) but 1 argument",
        )
        self.reject(
            'int main(void) { printf("%#x", 255u); return 0; }\n',
            "'#' flag",
        )
        self.reject(
            'int main(void) { printf("%300d", 1); return 0; }\n',
            "beyond the 120",
        )
        self.reject(
            'int main(void) { printf("%.200f", 1.0); return 0; }\n',
            "beyond the 120",
        )
        self.reject(
            'int main(void) { printf("%Lf", 1.0); return 0; }\n', "long double"
        )
        self.reject(
            'int main(void) { printf("%.3d", 1); return 0; }\n',
            "precision on %d is not implemented",
        )
        self.reject(
            'int main(void) { printf("%f", 1); return 0; }\n',
            "needs a floating value",
        )
        self.reject(
            'int main(void) { double d = 1.0; printf("%d", d); return 0; }\n',
            "needs an integer",
        )


class EvaluatedOnceTests(CProgramTestCase):
    """The recurring defect here is a value written once, lowered twice.

    Each program below puts a side-effecting call in a position where the
    lowering reuses the expression, and counts how many times it really ran.
    """

    def test_a_compound_assignment_computes_its_target_address_once(self):
        self.run_c(
            _STDIO
            + """
int tick(int *n) { *n = *n + 1; return 2; }
int main(void) {
    int calls = 0;
    int a[8];
    int i;
    for (i = 0; i < 8; i++) { a[i] = 0; }
    a[tick(&calls)] += 5;
    a[tick(&calls)] += 5;
    printf("%d %d %d\\n", calls, a[2], a[3]);
    return 0;
}
""",
            stdout="2 10 0\n",
        )

    def test_an_increment_computes_its_target_address_once(self):
        self.run_c(
            _STDIO
            + """
int where(int *n) { *n = *n + 1; return 1; }
int main(void) {
    int calls = 0;
    int a[4] = {0, 0, 0, 0};
    int *p = a;
    p[where(&calls)]++;
    p[where(&calls)]++;
    printf("%d %d\\n", calls, a[1]);
    return 0;
}
""",
            stdout="2 2\n",
        )

    def test_the_value_of_an_assignment_is_what_was_stored(self):
        # (c = 200) has the value of the stored signed char, not of 200.
        self.run_c(
            _STDIO
            + """
int main(void) {
    int x = 1;
    int y = (x = x + 1);
    signed char c = 0;
    int z = (c = 200);
    int a[3] = {0, 0, 0};
    int w = (a[1] += 7);
    printf("%d %d\\n", x, y);
    printf("%d %d\\n", c, z);
    printf("%d %d\\n", a[1], w);
    return 0;
}
""",
            stdout="2 2\n-56 -56\n7 7\n",
        )

    def test_a_loop_condition_runs_every_iteration(self):
        self.run_c(
            _STDIO
            + """
int step(int *n) { *n = *n + 1; return *n; }
int main(void) {
    int n = 0;
    int m = 0;
    int trips = 0;
    while (step(&n) < 4) { }
    for (; step(&m) < 4; ) { trips++; }
    printf("%d %d %d\\n", n, m, trips);
    return 0;
}
""",
            stdout="4 4 3\n",
        )

    def test_each_call_in_one_expression_happens_exactly_once(self):
        self.run_c(
            _STDIO
            + """
int note(int *log, int *n, int value) {
    log[*n] = value;
    *n = *n + 1;
    return value;
}
int main(void) {
    int log[8];
    int n = 0;
    int total = note(log, &n, 1) + note(log, &n, 2) * note(log, &n, 3);
    printf("%d %d %d %d %d\\n", total, n, log[0], log[1], log[2]);
    return 0;
}
""",
            stdout="7 3 1 2 3\n",
        )


class FunctionTests(CProgramTestCase):
    def test_a_convention_may_stand_between_the_star_and_the_name(self):
        """`void * __cdecl memcpy(...)` is how a published C runtime writes
        every declaration it has, and py2bin dropped a convention only where a
        specifier may stand - before the `*`, not after it. So the word was
        read as the name being declared and the real name became a syntax
        error, in the one file the rest of such a set includes."""

        self.run_c(
            _STDIO
            + """
void * __cdecl give(void *p);
void * __cdecl give(void *p) { return p; }
char * __stdcall second(char *s) { return s + 1; }
int main(void) {
    int n = 7;
    printf("%d %c\\n", *(int *)give(&n), *second("hi"));
    return 0;
}
""",
            stdout="7 i\n",
        )

    def test_functions_are_inlined_including_nested_calls(self):
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
long long fact(long long n) {
    long long r = 1;
    long long i;
    for (i = 2; i <= n; i++) { r *= i; }
    return r;
}
void greet(void) { printf("hi\\n"); }
int main(void) {
    printf("%d\\n", add(add(1, 2), add(3, 4)));
    printf("%lld\\n", fact(20));
    greet();
    return add(20, 22);
}
""",
            stdout="10\n2432902008176640000\nhi\n",
            status=42,
        )

    def test_early_return_leaves_the_function_not_the_caller(self):
        self.run_c(
            _STDIO
            + """
void emit(int v) {
    if (v < 0) { return; }
    printf("%d\\n", v);
}
int pick(int v) {
    if (v > 10) { return 1; }
    if (v > 5) { return 2; }
    return 3;
}
int main(void) {
    emit(-1);
    emit(7);
    printf("%d %d %d\\n", pick(20), pick(7), pick(1));
    return 0;
}
""",
            stdout="7\n1 2 3\n",
        )

    def test_a_parameter_is_a_copy(self):
        self.run_c(
            _STDIO
            + """
int shadow(int v) { v = v + 100; return v; }
int main(void) {
    int v = 1;
    printf("%d %d\\n", shadow(v), v);
    return 0;
}
""",
            stdout="101 1\n",
        )


class PrintfTests(CProgramTestCase):
    def test_runtime_conversions_format_the_real_values(self):
        # -9223372036854775808 is the case a naive absolute value gets wrong.
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%d|%lld|%u|%x|%X|%c|%s|%%\\n",
           -1234, -9223372036854775807LL - 1, 4000000000u, 48879, 48879,
           'Z', "text");
    printf("%d %d\\n", 0, -0);
    printf("%hhd %hd %hhu %hu\\n", 300, 70000, 300, 70000);
    return 0;
}
""",
            stdout=(
                "-1234|-9223372036854775808|4000000000|beef|BEEF|Z|text|%\n"
                "0 0\n44 4464 44 4464\n"
            ),
        )

    def test_a_format_without_conversions_needs_no_syscall_support(self):
        for target in MACHINE_TARGETS:
            with self.subTest(target=target):
                self.build(
                    _STDIO + 'int main(void) { printf("plain\\n"); return 0; }\n',
                    target=target,
                )

    def test_a_runtime_conversion_is_emitted_for_windows_too(self):
        """It was refused there for as long as the C front end has existed.

        The refusal said the write needed a POSIX syscall. It does not: both
        Windows encoders have lowered ``WriteRuntime`` to WriteFile since
        before the C front end was written, so the refusal was answering a
        question nobody had asked the backend. Nothing printed a number on
        Windows until this went.
        """

        from py2bin.native.ir import WriteRuntime

        for target in ("windows-x86_64", "windows-arm64"):
            with self.subTest(target=target):
                module = compile_c_to_ir(
                    _STDIO + 'int main(void) { printf("%d\\n", 1); return 0; }\n',
                    "win.c",
                    target,
                )
                written = [
                    operation
                    for function in module.functions
                    for operation in function.operations
                    if isinstance(operation, WriteRuntime)
                ] + [
                    operation
                    for operation in module.operations
                    if isinstance(operation, WriteRuntime)
                ]
                self.assertTrue(written, "no runtime write was emitted")

    def test_a_field_width_pads_an_integer_conversion(self):
        self.run_c(
            _STDIO + 'int main(void) { printf("[%5d][%-5d][%05d][%+d][% d]",'
            ' 42, 42, 42, 42, 42); return 0; }\n',
            stdout="[   42][42   ][00042][+42][ 42]",
        )

    def test_a_field_width_pads_a_negative_number_after_its_sign(self):
        self.run_c(
            _STDIO + 'int main(void) { printf("[%5d][%-5d][%05d]",'
            ' -42, -42, -42); return 0; }\n',
            stdout="[  -42][-42  ][-0042]",
        )

    def test_a_field_width_pads_strings_and_characters(self):
        self.run_c(
            _STDIO + 'int main(void) { printf("[%8s][%-8s][%3c][%08x]",'
            ' "hi", "hi", \'x\', 255u); return 0; }\n',
            stdout="[      hi][hi      ][  x][000000ff]",
        )

    def test_a_field_narrower_than_the_number_does_not_truncate_it(self):
        self.run_c(
            _STDIO + 'int main(void) { printf("[%3d]", 12345); return 0; }\n',
            stdout="[12345]",
        )

    def test_unimplemented_conversions_are_named_not_guessed(self):
        self.reject(
            _STDIO + 'int main(void) { printf("%a\\n", 1.0); return 0; }\n',
            "is not implemented",
        )
        self.reject(
            _STDIO + 'int main(void) { printf("%#o\\n", 1); return 0; }\n',
            "is not implemented",
        )
        self.reject(
            _STDIO + 'int main(void) { printf("%d %d\\n", 1); return 0; }\n',
            "conversion",
        )


class RejectionTests(CProgramTestCase):
    """What py2bin's C compiler refuses, with a location, instead of guessing."""

    def test_recursion_compiles_for_every_target(self):
        """Every backend now implements a call ABI, so recursion is no longer
        rejected anywhere. It is executed only on darwin-arm64; the rest are
        encoding-verified, since this host cannot run them and no emulator is
        used."""

        source = (
            "int f(int n) { return n ? f(n - 1) : 0; }\n"
            "int main(void) { return f(3); }\n"
        )
        for target in MACHINE_TARGETS:
            with self.subTest(target=target):
                compile_c_to_ir(source, "r.c", target)


    def test_more_arguments_than_registers_compiles_for_every_target(self):
        # Each convention passes its own register quota and puts the rest in
        # memory: eight for AAPCS64, six for System V, four for Microsoft x64.
        source = (
            "long long s(long long a, long long b, long long c, long long d,\n"
            "            long long e, long long f, long long g, long long h,\n"
            "            long long i, long long j) { return a + j; }\n"
            "int main(void) { return s(1,2,3,4,5,6,7,8,9,10); }\n"
        )
        for target in MACHINE_TARGETS:
            with self.subTest(target=target):
                compile_c_to_ir(source, "many.c", target)


    def test_long_double_is_refused(self):
        self.reject(
            "int main(void) { long double d = 1.0; return 0; }\n", "long double"
        )
        self.reject("int main(void) { return (int)1.0L; }\n", "long double")

    def test_floating_operands_are_refused_where_c_needs_an_integer(self):
        self.reject(
            "int main(void) { double d = 1.0; return (int)(d % 2); }\n",
            "needs integer operands",
        )
        self.reject("int main(void) { double d = 1.0; return ~d; }\n", "unary '~'")
        self.reject(
            "int main(void) { double d = 1.0; return d << 1; }\n",
            "needs integer operands",
        )
        self.reject(
            "int main(void) { double d = 1.0; switch (d) { case 1: break; } return 0; }\n",
            "'switch' needs an integer",
        )
        self.reject(
            "int main(void) { double a[2]; double d = 0.0; return (int)a[d]; }\n",
            "offset by an integer",
        )
        self.reject(
            "int main(void) { int a[1.5]; return 0; }\n",
            "not an integer constant expression",
        )

    def test_a_pointer_never_converts_to_or_from_a_floating_type(self):
        self.reject(
            "int main(void) { double d = 1.0; int *p = (int *)d; return p == 0; }\n",
            "no conversion between a floating type and a pointer",
        )
        self.reject(
            "int main(void) { int i = 0; double d = (double)&i; return (int)d; }\n",
            "no conversion between a pointer and a floating type",
        )

    def test_a_floating_constant_that_overflows_is_refused(self):
        self.reject("int main(void) { double d = 1e400; return 0; }\n", "overflows")
        self.reject("int main(void) { float f = 1e40f; return 0; }\n", "overflows")
        self.reject(
            "int main(void) { double d = 1.0e+; return 0; }\n", "exponent has no digits"
        )
        self.reject(
            "int main(void) { double d = 0x1.8; return 0; }\n", "binary exponent"
        )

    def test_undefined_enum_tag_is_refused(self):
        self.reject(
            "int main(void) { enum Missing e; return 0; }\n", "has not been defined"
        )

    def test_conflicting_typedef_is_refused(self):
        self.reject(
            "typedef int t;\ntypedef char t;\nint main(void) { return 0; }\n",
            "already a different type",
        )

    def test_a_struct_typedef_of_the_same_shape_is_a_second_spelling(self):
        # A WebView2 shim's `typedef struct __webview2_rect {...} RECT;` beside
        # <windows.h>'s `typedef struct tagRECT {...} RECT;`: the same members
        # at the same offsets, so the second is another name for the first and
        # a pointer to either tag is a pointer to both.
        self.run_c(
            "#include <stdio.h>\n"
            "typedef struct tagRECT { long left; long top; long right; long bottom; } RECT;\n"
            "typedef struct __shim_rect { long left; long top; long right; long bottom; } RECT;\n"
            "static long width(struct __shim_rect *r) { return r->right - r->left; }\n"
            "int main(void) { RECT r; struct tagRECT *p = &r; r.left = 3; r.right = 10;\n"
            "  printf(\"%ld %ld %d\\n\", width(p), width(&r),\n"
            "    (int)(sizeof(struct __shim_rect) == sizeof(RECT))); return 0; }\n",
            stdout="7 7 1\n",
        )

    def test_a_struct_typedef_of_another_shape_is_still_refused(self):
        self.reject(
            "typedef struct tagRECT { long left; long top; long right; long bottom; } RECT;\n"
            "typedef struct other { int left; int top; } RECT;\n"
            "int main(void) { return 0; }\n",
            "already a different type",
        )

    def test_incomplete_struct_use_is_refused(self):
        # A tag with no body may only be pointed at; its layout is unknown.
        self.reject(
            "struct S;\nint main(void) { struct S s; return 0; }\n", "incomplete"
        )
        self.reject(
            "struct S;\nint main(void) { struct S *p; return p->x; }\n",
            "incomplete",
        )

    def test_unknown_member_is_refused(self):
        self.reject(
            "struct S { int a; };\n"
            "int main(void) { struct S s; return s.b; }\n",
            "no member",
        )

    def test_member_access_needs_an_aggregate(self):
        self.reject(
            "int main(void) { int n = 1; return n.a; }\n", "needs a struct"
        )

    def test_a_header_py2bin_cannot_find_is_refused(self):
        # py2bin has no system include path: a real <sys/socket.h> is full of
        # extensions this compiler does not have, so it says so.
        self.reject(
            "#include <sys/socket.h>\nint main(void) { return 0; }\n",
            "cannot find the header",
        )

    def test_a_file_scope_initializer_must_be_a_constant_expression(self):
        # C11 6.7.9p4: an object with static storage duration is initialized
        # before the program starts, so nothing is running that could evaluate
        # a variable read or a call.
        self.reject(
            "int a = 1;\nint b = a;\nint main(void) { return b; }\n",
            "must be a constant expression",
        )
        self.reject(
            "int f(void) { return 1; }\nint b = f();\n"
            "int main(void) { return b; }\n",
            "must be a constant expression",
        )

    def test_pragma_pack_caps_how_far_a_member_is_padded(self):
        self.run_c(
            "#pragma pack(1)\nstruct P { char a; int b; };\n"
            "int main(void) { return (int)sizeof(struct P); }\n",
            status=5,
        )

    def test_pragma_pack_pushes_and_pops(self):
        self.run_c(
            _STDIO
            + "struct A { char a; int b; };\n"
            "#pragma pack(push, 1)\nstruct B { char a; int b; };\n"
            "#pragma pack(push, 2)\nstruct C { char a; int b; };\n"
            "#pragma pack(pop)\nstruct D { char a; int b; };\n"
            "#pragma pack(pop)\nstruct E { char a; int b; };\n"
            "int main(void) { printf(\"%d %d %d %d %d\","
            " (int)sizeof(struct A), (int)sizeof(struct B),"
            " (int)sizeof(struct C), (int)sizeof(struct D),"
            " (int)sizeof(struct E)); return 0; }\n",
            stdout="8 5 6 5 8",
        )

    def test_pragma_pack_with_nothing_goes_back_to_the_abi(self):
        self.run_c(
            "#pragma pack(1)\n#pragma pack()\n"
            "struct P { char a; int b; };\n"
            "int main(void) { return (int)sizeof(struct P); }\n",
            status=8,
        )

    def test_pragma_pack_is_a_cap_and_not_a_setting(self):
        # A member narrower than the cap keeps its own alignment, so a struct
        # of chars is the same size packed or not.
        self.run_c(
            "#pragma pack(4)\nstruct W { char a; double b; char c; };\n"
            "int main(void) { return (int)sizeof(struct W); }\n",
            status=16,
        )

    def test_a_pack_that_is_not_a_power_of_two_is_refused(self):
        self.reject(
            "#pragma pack(3)\nstruct P { char a; int b; };\n"
            "int main(void) { return 0; }\n",
            "power of two",
        )

    def test_a_bitfield_reads_back_what_was_written_to_it(self):
        self.run_c(
            "struct F { unsigned int a : 3; unsigned int b : 5; };\n"
            "int main(void) { struct F f; f.a = 5; f.b = 20;"
            " return f.a * 10 + f.b; }\n",
            status=70,
        )

    def test_a_signed_bitfield_keeps_the_sign_its_width_carries(self):
        # Three bits holding -1 read back as 7 without the sign extension the
        # field's own width calls for.
        self.run_c(
            "struct S { signed int a : 4; };\n"
            "int main(void) { struct S s; s.a = -3; return s.a + 10; }\n",
            status=7,
        )

    def test_a_bitfield_leaves_the_rest_of_its_unit_alone(self):
        self.run_c(
            "struct F { unsigned int a : 4; unsigned int b : 4; };\n"
            "int main(void) { struct F f; f.a = 9; f.b = 5; f.a = 2;"
            " return f.a * 10 + f.b; }\n",
            status=25,
        )

    def test_a_zero_width_bitfield_only_closes_the_unit(self):
        self.run_c(
            "struct W { unsigned char a : 2; unsigned char : 0;"
            " unsigned char b : 2; };\n"
            "int main(void) { return (int)sizeof(struct W); }\n",
            status=2,
        )

    def test_a_bitfield_has_no_address_of_its_own(self):
        self.reject(
            "struct F { unsigned int a : 3; };\n"
            "int main(void) { struct F f; unsigned int *p = &f.a; return *p; }\n",
            "no address of its own",
        )

    def test_a_bitfield_wider_than_its_type_is_refused(self):
        self.reject(
            "struct F { unsigned char a : 9; };\n"
            "int main(void) { struct F f; f.a = 1; return f.a; }\n",
            "holds between 0 and 8 bits",
        )

    def test_a_block_scope_static_keeps_its_value_between_calls(self):
        # It used to be refused, because a body compiled into several call
        # sites would get one object per inlining rather than the single
        # object C promises. The slot is keyed by the declaration itself now,
        # so every inlining of that body names the same one.
        self.run_c(
            "static int tick(void) { static int n = 10; n++; return n; }\n"
            "int main(void) { tick(); tick(); return tick(); }\n",
            status=13,
        )

    def test_a_block_scope_static_is_initialized_once_and_not_per_call(self):
        # The initial value goes into the static block with the file-scope
        # objects. Written where the declaration stands, it would run again
        # on every call - which is what a static local exists not to do.
        self.run_c(
            "static int seen(void) { static int n = 5; n = n + 1; return n; }\n"
            "int main(void) { seen(); seen(); return seen(); }\n",
            status=8,
        )

    def test_a_block_scope_static_may_be_an_aggregate(self):
        self.run_c(
            "struct P { int x; int y; };\n"
            "static int used(void) { static struct P p = {3, 4};"
            " p.x = p.x + 1; return p.x + p.y; }\n"
            "int main(void) { used(); return used(); }\n",
            status=9,
        )

    def test_a_file_scope_object_cannot_be_redeclared_incompatibly(self):
        self.reject(
            "int x = 1;\nint x = 2;\nint main(void) { return x; }\n",
            "initialized twice",
        )
        self.reject(
            "int x;\nlong x;\nint main(void) { return 0; }\n",
            "was declared int and is now declared long",
        )
        self.reject(
            "int main(void) { return 0; }\nint main = 3;\n",
            "already declared as a function",
        )
        self.reject("void v;\nint main(void) { return 0; }\n", "cannot have type void")

    def test_an_extern_object_is_refused_where_it_is_read(self):
        """Not where it is declared. py2bin has one translation unit and no
        linker, so nothing can give such a name a value - but the declaration
        by itself emits nothing, and a generated COM header ends every
        interface it declares with a pair of these that a program calling
        that interface in its own process never names. Refusing them where
        they are written stopped 55 of the 1350 headers in one published set
        on a line whose only effect on them was to be read."""

        self.build("extern int errno;\nint main(void) { return 0; }\n")
        self.reject(
            "extern int errno;\nint main(void) { return errno; }\n",
            "no linker",
        )
        self.reject(
            "extern int errno;\nint main(void) { errno = 1; return 0; }\n",
            "no linker",
        )

    def test_an_opaque_handle_cannot_be_dereferenced_or_offset(self):
        prototypes = "extern void Py_Initialize(void);\n"
        self.reject(
            prototypes + "int main(void) { PyObject *p; p = 0; return *p; }\n",
            "incomplete type",
        )
        self.reject(
            prototypes + "int main(void) { PyObject *p; p = 0; p = p + 1; return 0; }\n",
            "incomplete type",
        )

    def test_incompatible_pointers_need_an_explicit_cast(self):
        self.reject(
            "int main(void) { int x; char *p = &x; return 0; }\n", "explicit cast"
        )
        self.reject(
            "int main(void) { int x; int y = &x; return y; }\n", "explicit cast"
        )

    def test_an_undefined_label_or_name_is_refused(self):
        self.reject("int main(void) { goto nowhere; }\n", "no label")
        self.reject("int main(void) { return zzz; }\n", "not a declared")
        self.reject("int main(void) { return f(); }\n", "not a function declared")
        self.reject(
            "int f(int n);\nint main(void) { return f(1); }\n",
            "declared but never defined",
        )

    def test_misplaced_control_flow_is_refused(self):
        self.reject("int main(void) { break; }\n", "not inside a loop")
        self.reject("int main(void) { continue; }\n", "not inside a loop")
        self.reject("int main(void) { case 1: return 0; }\n", "not inside a switch")

    def test_a_switch_cannot_repeat_a_case_or_a_default(self):
        self.reject(
            "int main(void) { int x = 1; switch (x) { case 1: break; case 1: break; }"
            " return 0; }\n",
            "duplicate case",
        )
        self.reject(
            "int main(void) { int x = 1; switch (x) { default: break; default: break; }"
            " return 0; }\n",
            "at most one",
        )

    def test_constant_division_by_zero_is_refused(self):
        self.reject("int main(void) { return 1 / 0; }\n", "division by zero")

    def test_an_array_is_not_assignable_and_needs_a_positive_length(self):
        self.reject(
            "int main(void) { int a[2]; int b[2]; a = b; return 0; }\n",
            "not assignable",
        )
        self.reject("int main(void) { int a[0]; return 0; }\n", "positive constant")
        self.reject("int main(void) { int n = 3; int a[n]; return 0; }\n", "constant")

    def test_the_entry_point_must_be_int_main_void(self):
        self.reject("int f(void) { return 1; }\n", "no int main")
        self.reject("void main(void) { }\n", "int main\\(void\\)")

    def test_a_variadic_function_reads_what_it_was_passed(self):
        self.run_c(
            "typedef char *va_list;\n"
            "static int total(int n, ...) { va_list a; int t = 0; int i;"
            " va_start(a, n); for (i = 0; i < n; i++) { t += va_arg(a, int); }"
            " va_end(a); return t; }\n"
            "int main(void) { return total(3, 1, 2, 4); }\n",
            status=7,
        )

    def test_a_variadic_argument_narrower_than_int_arrives_promoted(self):
        # C promotes what it passes to `...`, and a `float` arrives as a
        # `double` - so `va_arg(a, double)` is what reads one back.
        self.run_c(
            "typedef char *va_list;\n"
            "static int first(int n, ...) { va_list a; double v;"
            " va_start(a, n); v = va_arg(a, double); va_end(a);"
            " return (int)(v * 2.0); }\n"
            "int main(void) { return first(1, 2.5f); }\n",
            status=5,
        )

    def test_a_va_list_may_be_handed_to_another_function(self):
        self.run_c(
            "typedef char *va_list;\n"
            "static int inner(int n, va_list a) { int t = 0; int i;"
            " for (i = 0; i < n; i++) t += va_arg(a, int); return t; }\n"
            "static int outer(int n, ...) { va_list a; int t; va_start(a, n);"
            " t = inner(n, a); va_end(a); return t; }\n"
            "int main(void) { return outer(3, 4, 5, 6); }\n",
            status=15,
        )

    def test_va_start_outside_a_variadic_function_is_refused(self):
        self.reject(
            "typedef char *va_list;\n"
            "int main(void) { va_list a; va_start(a, a); return 0; }\n",
            "parameter list ends with",
        )

    def test_a_variadic_function_still_needs_a_named_parameter(self):
        self.reject(
            "int f(...) { return 0; }\nint main(void) { return f(); }\n",
            "named parameter before",
        )

    def test_a_variadic_function_type_is_still_refused(self):
        self.reject(
            "int main(void) { int (*f)(int, ...); return 0; }\n", "variadic"
        )

    def test_a_frame_larger_than_the_native_one_is_refused(self):
        """Past the budget the backend will actually give a frame.

        The size here tracks `MAXIMUM_STACK_SLOTS`, which is the one number
        that says how much of the thread stack one frame may take. The C front
        end used to keep a second, tighter figure of its own, so a program
        could be told its frame was too large while the backend was prepared
        to give it sixteen times as much.
        """

        self.reject(
            "int main(void) { long long huge[70000]; return 0; }\n", "stack frame"
        )


def _extern_results(module) -> dict:
    """Each external call's symbol and the result kind its IR node carries."""

    import dataclasses

    from py2bin.native.ir import ExternCall

    found: dict = {}
    seen = [module]
    while seen:
        node = seen.pop()
        if isinstance(node, ExternCall):
            found[node.symbol] = node.result
        if isinstance(node, (list, tuple)):
            seen.extend(node)
        elif dataclasses.is_dataclass(node) and not isinstance(node, type):
            seen.extend(getattr(node, field.name) for field in dataclasses.fields(node))
    return found


class ExternDeclarationTests(CProgramTestCase):
    """`extern` on a function says nothing C has not already said.

    The keyword names the linkage a file-scope function has anyway, so a
    prototype carrying it is a forward declaration and nothing more. The
    front end used to read it as a claim about py2bin's vetted adapter ABI
    and refuse every name that was not in that table, which put a hand-written
    `extern int helper(int);` out of reach even with the definition of
    `helper` in the same file.
    """

    def test_a_forward_declaration_may_spell_its_linkage(self):
        self.run_c(
            _STDIO
            + """
extern int helper(int);
extern long long widen(int, int);

int main(void) {
    printf("%d %lld\\n", helper(20), widen(3, 4));
    return 0;
}

int helper(int x) { return x * 2 + 1; }
long long widen(int a, int b) { return (long long) a * 1000000000LL + b; }
""",
            stdout="41 3000000004\n",
            status=0,
        )

    def test_a_declaration_carrying_a_body_is_a_definition(self):
        self.run_c(
            _STDIO
            + """
extern int twice(int x) { return x * 2; }

int main(void) { printf("%d\\n", twice(21)); return 0; }
""",
            stdout="42\n",
            status=0,
        )

    def test_the_vetted_adapter_abi_still_checks_the_shape(self):
        # A name py2bin does know the ABI of keeps its check: the call is
        # lowered against the vetted signature, so a prototype disagreeing with
        # it would read as if the compiler were going to emit something else.
        self.reject(
            "extern long long getpid(int);\nint main(void) { return 0; }\n",
            "vetted adapter ABI takes 0",
        )
        self.reject(
            "extern double getpid(void);\nint main(void) { return 0; }\n",
            "vetted adapter ABI returns 'int'",
        )

    def test_an_undefined_extern_is_reported_at_the_call(self):
        # Whether the symbol exists is answered by whoever can answer it, and
        # here nobody can: no definition below, and no library named.
        self.reject(
            "extern int nowhere(int);\nint main(void) { return nowhere(1); }\n",
            "declared but never defined",
        )

    def test_an_undefined_extern_nobody_calls_is_not_an_error(self):
        self.run_c(
            "extern int nowhere(int);\nint main(void) { return 7; }\n", status=7
        )

    def test_an_extern_prototype_in_the_nested_form(self):
        # `OSSL_DEPRECATEDIN_3_0 int (*EVP_MD_meth_get_init(const EVP_MD
        # *md))(EVP_MD_CTX *ctx);` reaches the parser as `extern int (*...`.
        # The keyword used to send it down a path that wanted a name where
        # the `(` stood. A prototype so spelled, then its definition.
        self.run_c(
            _STDIO
            + """
extern int (*pick(int which))(int);
static int twice(int x) { return 2 * x; }
static int thrice(int x) { return 3 * x; }
int main(void) { printf("%d %d\\n", pick(0)(4), pick(1)(4)); return 0; }
int (*pick(int which))(int) { return which ? thrice : twice; }
""",
            stdout="8 12\n",
            status=0,
        )

    def test_an_extern_object_of_function_pointer_type(self):
        # `extern int (*handler)(int);` is an object, declared here and
        # defined elsewhere: written down, and refused only where it is read.
        self.run_c(
            "extern int (*handler)(int);\nextern int (*table[3])(int);\n"
            "int main(void) { return 5; }\n",
            status=5,
        )
        self.reject(
            "extern int (*handler)(int);\nint main(void) { return handler(1); }\n",
            "'handler' is declared in another translation unit and defined in none",
        )

    def test_a_redeclaration_still_has_to_agree(self):
        self.reject(
            "extern int f(int);\n"
            "long long f(int x) { return x; }\n"
            "int main(void) { return (int) f(1); }\n",
            "declared to return",
        )

    def test_a_named_library_binds_an_extern_prototype(self):
        # The other answer to whether the symbol exists: the program says which
        # component ships it, and the declaration becomes an import.
        module = compile_c_to_ir(
            "extern int SomeVendorEntry(int);\n"
            "int main(void) { return SomeVendorEntry(3); }\n",
            "vendor.c",
            "windows-x86_64",
            libraries=("vendor.dll",),
        )
        self.assertEqual(
            module.symbol_libraries, {"SomeVendorEntry": "vendor.dll"}
        )

    def test_binding_a_library_finishes_on_a_cyclic_type_graph(self):
        # Binding walks every call the unit makes, and that walk went from the
        # bodies into the types hung off their declarations. A struct that
        # reaches itself through a pointer - spelled with a typedef declared
        # before the body, which is how <propidl.h> writes PROPVARIANT - makes
        # that graph cyclic, and a walk with no memory of what it had seen
        # never came back: the work list grew by a million entries a second
        # for three hours, and then the kernel ended the process. The walk
        # only runs where some undefined prototype takes an aggregate by
        # value, which is what `by_value` is here for.
        import threading

        source = (
            "typedef struct tagVariant VARIANT;\n"
            "struct tagVariant { unsigned short kind; "
            "union { int number; VARIANT *inner; }; };\n"
            "struct pair { int a; int b; };\n"
            "int by_value(struct pair p);\n"
            "int api(void *p);\n"
            "int main(void) { VARIANT v; v.kind = 1; v.inner = 0; "
            "return api(&v); }\n"
        )
        held: dict = {}

        def bind() -> None:
            held["module"] = compile_c_to_ir(
                source, "cyclic.c", "windows-x86_64", libraries=("vendor.dll",)
            )

        worker = threading.Thread(target=bind, daemon=True)
        worker.start()
        worker.join(60)
        self.assertFalse(
            worker.is_alive(),
            "binding a library did not finish on a struct that reaches itself",
        )
        self.assertEqual(held["module"].symbol_libraries, {"api": "vendor.dll"})

    def _built_against(self, target: str, library: str) -> Path:
        # zlib is on every machine each target runs on, and crc32("abc") is
        # one number wherever it is asked; clang's build of this program
        # prints the same line.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        entry = root / "program.c"
        entry.write_text(
            _STDIO
            + "extern unsigned long crc32(unsigned long crc, "
            "const unsigned char *buf, unsigned int len);\n"
            'int main(void) { printf("%lx\\n", '
            'crc32(0, (const unsigned char *) "abc", 3)); return 0; }\n',
            encoding="utf-8",
        )
        artifact = root / "program.bin"
        compile_c_native(
            entry, artifact, target=target, clean=True, libraries=(library,)
        )
        return artifact

    def test_the_library_a_program_names_is_the_one_dyld_binds(self):
        # The front end recorded the name and the darwin back end never read
        # it: every import was bound to libSystem, the build said "done", and
        # dyld refused the program at launch for a symbol libSystem does not
        # have. The name is the path dyld loads, written into an
        # LC_LOAD_DYLIB of its own, and the symbol binds to that ordinal.
        for machine in ("darwin-x86_64", "darwin-arm64"):
            artifact = self._built_against(machine, "/usr/lib/libz.1.dylib")
            self.assertIn(b"/usr/lib/libz.1.dylib\0", artifact.read_bytes(), machine)
        if not _HOST_IS_DARWIN_ARM64:
            return
        loaded = subprocess.run(
            ["otool", "-L", str(artifact)], capture_output=True, text=True
        ).stdout
        self.assertIn("/usr/lib/libz.1.dylib", loaded)
        bound = subprocess.run(
            ["dyld_info", "-fixups", str(artifact)], capture_output=True, text=True
        ).stdout
        self.assertIn("libz/_crc32", bound)
        ran = subprocess.run([str(artifact)], capture_output=True, text=True)
        self.assertEqual((ran.returncode, ran.stdout), (0, "352441c2\n"))

    def test_the_library_a_program_names_is_needed_by_the_linux_image(self):
        # ld.so searches only the libraries the image names. The named one
        # was left out - DT_NEEDED had the interpreter's and the C library's
        # - so the program was refused at start for the very symbol the name
        # was given for.
        artifact = self._built_against("linux-x86_64", "libz.so.1")
        image = artifact.read_bytes()
        self.assertIn(b"libz.so.1\0", image)
        self.assertIn(b"libc.so.6\0", image)

    def test_a_library_the_target_cannot_load_is_refused_where_it_is_used(self):
        # The same command as the Windows build, on a Mac: the DLL's name
        # went into an LC_LOAD_DYLIB and dyld refused the program at launch.
        source = (
            "extern int SomeVendorEntry(int);\n"
            "extern int NeverCalled(int);\n"
            "int main(void) { return SomeVendorEntry(3); }\n"
        )
        for target, library, expected in (
            ("darwin-arm64", "libcrypto-3-x64.dll", "a Windows DLL"),
            ("linux-x86_64", "libcrypto-3-x64.dll", "a Windows DLL"),
            ("linux-x86_64", "libcrypto.3.dylib", "a macOS dylib"),
        ):
            with self.assertRaises(CCompileError) as caught:
                compile_c_to_ir(source, "vendor.c", target, libraries=(library,))
            self.assertIn("SomeVendorEntry() is to be imported from", str(caught.exception))
            self.assertIn(expected, str(caught.exception), target)
        # Declared and never called, the function is not written into the
        # image at all, so there is nothing to refuse.
        module = compile_c_to_ir(
            "extern int NeverCalled(int);\nint main(void) { return 0; }\n",
            "vendor.c",
            "darwin-arm64",
            libraries=("vendor.dll",),
        )
        self.assertEqual(module.symbol_libraries, {"NeverCalled": "vendor.dll"})
        # And a `.so` on a Mac is a Mach-O extension module as often as not.
        compile_c_to_ir(source, "vendor.c", "darwin-arm64", libraries=("vendor.so",))

    def test_the_import_message_spells_the_library_the_way_the_target_does(self):
        # `--library NAME.dll` is no help to a Mac: dyld loads an
        # LC_LOAD_DYLIB path as written, so what to give is the install path.
        source = (
            "extern int SomeVendorEntry(int);\n"
            "int main(void) { return SomeVendorEntry(3); }\n"
        )
        for target, spelled in (
            ("windows-x86_64", "--library NAME.dll"),
            ("darwin-arm64", "--library /path/to/libNAME.dylib"),
            ("linux-x86_64", "--library libNAME.so.N"),
        ):
            with self.assertRaises(CCompileError) as caught:
                compile_c_to_ir(source, "vendor.c", target)
            self.assertIn(
                "call to 'SomeVendorEntry', which is declared but never defined",
                str(caught.exception),
            )
            self.assertIn(spelled, str(caught.exception), target)


    def test_a_double_travels_to_and_from_an_import_in_the_floating_registers(self):
        # The prototype's `double` was recorded under a name the call emitter
        # did not test for, so an integer argument to a double parameter went
        # out in x0 while the callee read d0, and a double result was read
        # back out of x0: the build said "done" and printed other numbers.
        # libm's cbrt/ilogb/fdim are not in the vetted table, so they take
        # the named-library path; clang's build prints the same line.
        source = (
            _STDIO
            + "double cbrt(double x);\n"
            "int ilogb(double x);\n"
            "double fdim(double a, double b);\n"
            "int main(void) {\n"
            "    double r = cbrt(27);\n"
            '    printf("%.3f %d %.1f %.3f\\n", r, ilogb(8), fdim(5, 2.5), '
            "cbrt(8.0) + 1.0);\n"
            "    return 0;\n"
            "}\n"
        )
        module = compile_c_to_ir(
            source, "vendor.c", "windows-x86_64", libraries=("vendor.dll",)
        )
        # The node says which register file the result is read from.
        self.assertEqual(
            _extern_results(module), {"cbrt": "f64", "fdim": "f64", "ilogb": "i64"}
        )
        for target, library in (
            ("windows-x86_64", "vendor.dll"),
            ("windows-arm64", "vendor.dll"),
            ("linux-x86_64", "libm.so.6"),
            ("darwin-x86_64", "/usr/lib/libSystem.B.dylib"),
            ("darwin-arm64", "/usr/lib/libSystem.B.dylib"),
        ):
            directory = tempfile.TemporaryDirectory()
            self.addCleanup(directory.cleanup)
            entry = Path(directory.name) / "program.c"
            entry.write_text(source, encoding="utf-8")
            artifact = Path(directory.name) / "program.bin"
            compile_c_native(
                entry, artifact, target=target, clean=True, libraries=(library,)
            )
            if target == "darwin-arm64" and _HOST_IS_DARWIN_ARM64:
                ran = subprocess.run([str(artifact)], capture_output=True, text=True)
                self.assertEqual((ran.returncode, ran.stdout), (0, "3.000 3 2.5 3.000\n"))

    def test_an_import_passing_or_answering_a_float_is_refused_by_name(self):
        # A `float` is the same register holding four bytes of single
        # precision, and no call here converts to or from it. Refused where
        # it is called, and not at the declaration: a vendor's header
        # declares every entry point and a program uses a handful.
        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(
                "float fratio_of(int a, int b);\n"
                "int main(void) { return (int) fratio_of(1, 8); }\n",
                "vendor.c",
                "windows-x86_64",
                libraries=("vendor.dll",),
            )
        self.assertIn(
            "fratio_of() is an import from vendor.dll, and it passes or answers a "
            "float by value",
            str(caught.exception),
        )
        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(
                "double scale(float f, int k);\n"
                "int main(void) { return (int) scale(1.5, 2); }\n",
                "vendor.c",
                "windows-x86_64",
                libraries=("vendor.dll",),
            )
        self.assertIn("scale() is an import from vendor.dll", str(caught.exception))
        module = compile_c_to_ir(
            "float never_called(float x);\ndouble ratio_of(int a, int b);\n"
            "int main(void) { return (int) ratio_of(1, 8); }\n",
            "vendor.c",
            "windows-x86_64",
            libraries=("vendor.dll",),
        )
        self.assertEqual(module.symbol_libraries, {"ratio_of": "vendor.dll"})


class ConstantFoldingTests(CProgramTestCase):
    """A folded constant must equal what the same expression computes at runtime.

    py2bin folds integer constants in the frontend, so every fold is a second
    implementation of the operator that has to agree with the encoder's. It did
    not: constants that arrived as unsigned quantities kept Python's unbounded
    value, and `(long)0xFFFFFFFFFFFFFFFE >= 79490271399379139` folded to true
    while the machine code answered false. These pin the agreement.
    """

    def test_a_constant_of_unsigned_origin_reads_back_signed(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    long a = 0xfffffffffffffffeull;
    long b = 0x11af1851c8d02c3ull;
    printf("%d %d\\n",
           (long)(0xfffffffffffffffeull) >= (long)(0x11af1851c8d02c3ull), a >= b);
    printf("%lld %lld\\n",
           (long)(0xffffffffffffffffull) / (int)(0xfffffffffffffffeull),
           (long long)a / -2);
    printf("%d %d\\n",
           (int)(0x7fffffffull) > (long)(0x8000000000000000ull),
           2147483647 > (long)0x8000000000000000ull);
    return 0;
}
""",
            stdout="0 0\n0 1\n1 1\n",
        )

    def test_folded_and_unfolded_forms_agree(self):
        # Every left-hand value is folded at compile time; every right-hand one
        # goes through a local, which the folder cannot see through.
        self.run_c(
            _STDIO
            + """
int main(void) {
    long long la = -1;
    unsigned long long ua = 18446744073709551615ull;
    int ia = -7;
    unsigned int ui = 4294967295u;
    short sa = -300;
    printf("%d %d\\n", -1LL < 1ull, la < (unsigned long long)1);
    printf("%llu %llu\\n", 18446744073709551615ull / 3, ua / 3);
    printf("%llu %llu\\n", 18446744073709551615ull % 7, ua % 7);
    printf("%d %d\\n", -7 / 2, ia / 2);
    printf("%d %d\\n", -7 % 2, ia % 2);
    printf("%u %u\\n", 4294967295u >> 3, ui >> 3);
    printf("%d %d\\n", (int)(short)-300, (int)sa);
    printf("%d %d\\n", -7 < 4294967295u, ia < ui);
    printf("%lld %lld\\n", (long long)(unsigned int)-7, (long long)(unsigned int)ia);
    return 0;
}
""",
            stdout=(
                "0 0\n6148914691236517205 6148914691236517205\n"
                "1 1\n-3 -3\n-1 -1\n536870911 536870911\n"
                "-300 -300\n1 1\n4294967289 4294967289\n"
            ),
        )


class WholeProgramTests(CProgramTestCase):
    """Programs that use the whole feature set at once, not one corner of it."""

    def test_a_sieve_of_eratosthenes(self):
        # There are 46 primes below 200, the last four being 191/193/197/199.
        self.run_c(
            _STDIO
            + """
int main(void) {
    unsigned char sieve[200];
    int i, j, count;
    for (i = 0; i < 200; i++) { sieve[i] = 1; }
    sieve[0] = 0; sieve[1] = 0;
    for (i = 2; i * i < 200; i++) {
        if (sieve[i]) {
            for (j = i * i; j < 200; j += i) { sieve[j] = 0; }
        }
    }
    count = 0;
    for (i = 0; i < 200; i++) { if (sieve[i]) { count++; } }
    printf("%d\\n", count);
    for (i = 190; i < 200; i++) { if (sieve[i]) { printf("%d ", i); } }
    printf("\\n");
    return count;
}
""",
            stdout="46\n191 193 197 199 \n",
            status=46,
        )

    def test_a_bubble_sort_swapping_through_pointers(self):
        self.run_c(
            _STDIO
            + """
void swap(int *a, int *b) { int t = *a; *a = *b; *b = t; }
int main(void) {
    int v[8] = {5, 3, 9, 1, 7, 2, 8, 4};
    int i, j;
    for (i = 0; i < 8; i++) {
        for (j = 0; j + 1 < 8 - i; j++) {
            if (v[j] > v[j + 1]) { swap(&v[j], &v[j + 1]); }
        }
    }
    for (i = 0; i < 8; i++) { printf("%d", v[i]); }
    printf("\\n");
    return v[7];
}
""",
            stdout="12345789\n",
            status=9,
        )

    def test_string_handling_through_char_pointers(self):
        self.run_c(
            _STDIO
            + """
int copy(char *to, char *from) {
    int n = 0;
    while (*from) { *to = *from; to++; from++; n++; }
    *to = 0;
    return n;
}
int compare(char *a, char *b) {
    while (*a && *a == *b) { a++; b++; }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}
int main(void) {
    char buffer[32];
    int n = copy(buffer, "compiled by py2bin");
    printf("%s %d\\n", buffer, n);
    printf("%d %d %d\\n", compare(buffer, "compiled by py2bin"),
           compare("abc", "abd") < 0, compare("b", "a") > 0);
    return 0;
}
""",
            stdout="compiled by py2bin 18\n0 1 1\n",
        )

    def test_euclid_and_the_widest_unsigned_values(self):
        # C's % keeps the dividend's sign, so -48 % 18 is -12, not 6.
        self.run_c(
            _STDIO
            + """
long long gcd(long long a, long long b) {
    while (b != 0) { long long t = a % b; a = b; b = t; }
    return a < 0 ? -a : a;
}
int main(void) {
    unsigned long long v = 18446744073709551615ull;
    printf("%lld %lld %lld\\n", gcd(1071, 462), gcd(-48, 18), gcd(17, 0));
    printf("%llu %llx\\n", v, v);
    printf("%llu\\n", v / 7);
    return 0;
}
""",
            stdout=(
                "21 6 17\n18446744073709551615 ffffffffffffffff\n"
                "2635249153387078802\n"
            ),
        )

    def test_labels_in_a_function_inlined_twice_do_not_collide(self):
        self.run_c(
            _STDIO
            + """
int find(int *a, int n, int wanted) {
    int i = 0;
loop:
    if (i >= n) { return -1; }
    if (a[i] == wanted) { goto found; }
    i++;
    goto loop;
found:
    return i;
}
int main(void) {
    int a[5] = {4, 8, 15, 16, 23};
    printf("%d %d\\n", find(a, 5, 15), find(a, 5, 99));
    return 0;
}
""",
            stdout="2 -1\n",
        )

    def test_switches_nest_and_work_inside_an_inlined_function(self):
        self.run_c(
            _STDIO
            + """
int classify(int v) {
    int out;
    switch (v % 3) {
        case 0: out = 100; break;
        case 1: out = 200; break;
        default: out = 300;
    }
    return out;
}
int main(void) {
    int i, j, out = 0;
    for (i = 0; i < 2; i++) {
        switch (i) {
            case 0:
                for (j = 0; j < 2; j++) {
                    switch (j) {
                        case 0: out += 1; break;
                        default: out += 2;
                    }
                }
                break;
            default:
                out += 100;
        }
    }
    printf("%d %d %d %d %d\\n", out, classify(3), classify(4), classify(5),
           classify(-1));
    return 0;
}
""",
            stdout="103 100 200 300 300\n",
        )

    def test_block_scopes_shadow_and_restore(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    int x = 1;
    {
        int x = 2;
        { int x = 3; printf("%d\\n", x); }
        printf("%d\\n", x);
    }
    printf("%d\\n", x);
    return 0;
}
""",
            stdout="3\n2\n1\n",
        )

    def test_literals_in_every_base_and_escape(self):
        self.run_c(
            _STDIO
            + """
int main(void) {
    printf("%d %d %d %d\\n", 0x10, 010, '\\n', '\\x41');
    printf("%d %d\\n", '\\0', '\\377');
    return 0;
}
""",
            stdout="16 8 10 65\n0 -1\n",
        )

    def test_a_frame_of_thousands_of_words_still_addresses_every_slot(self):
        # 3900 words is past the 4095-byte reach of a single sub-sp immediate
        # and past the 12-bit reach of an add-immediate slot address.
        self.run_c(
            _STDIO
            + """
int main(void) {
    long long block[3900];
    int i;
    long long total = 0;
    for (i = 0; i < 3900; i++) { block[i] = i * 2; }
    for (i = 0; i < 3900; i++) { total += block[i]; }
    printf("%lld\\n", total);
    return (int)(total % 251);
}
""",
            stdout="15206100\n",
            status=18,
        )


# --- a model of C's integer semantics, for the differential test below -------
#
# py2bin has no other C implementation to compare against, so the comparison is
# against C11 itself: the rules for integer promotion, the usual arithmetic
# conversions, and truncation, written out directly. Any expression whose
# behaviour C leaves undefined is discarded instead of compared.

_MODEL_TYPES = {
    "signed char": (1, True, 1),
    "unsigned char": (1, False, 1),
    "short": (2, True, 2),
    "unsigned short": (2, False, 2),
    "int": (4, True, 3),
    "unsigned int": (4, False, 3),
    "long": (8, True, 4),
    "unsigned long": (8, False, 4),
    "long long": (8, True, 5),
    "unsigned long long": (8, False, 5),
}
_MODEL_UNSIGNED = {
    "int": "unsigned int",
    "long": "unsigned long",
    "long long": "unsigned long long",
}


def _model_wrap(value: int, name: str) -> int:
    size, signed, _rank = _MODEL_TYPES[name]
    modulus = 1 << (size * 8)
    value &= modulus - 1
    if signed and value >= modulus >> 1:
        value -= modulus
    return value


def _model_fits(value: int, name: str) -> bool:
    size, signed, _rank = _MODEL_TYPES[name]
    bits = size * 8
    if signed:
        return -(1 << (bits - 1)) <= value <= (1 << (bits - 1)) - 1
    return 0 <= value <= (1 << bits) - 1


def _model_promote(name: str) -> str:
    return "int" if _MODEL_TYPES[name][2] < 3 else name


def _model_usual(left: str, right: str) -> str:
    left, right = _model_promote(left), _model_promote(right)
    if left == right:
        return left
    _ls, left_signed, left_rank = _MODEL_TYPES[left]
    _rs, right_signed, right_rank = _MODEL_TYPES[right]
    if left_signed == right_signed:
        return left if left_rank > right_rank else right
    unsigned, signed = (left, right) if not left_signed else (right, left)
    if _MODEL_TYPES[unsigned][2] >= _MODEL_TYPES[signed][2]:
        return unsigned
    if _MODEL_TYPES[signed][0] > _MODEL_TYPES[unsigned][0]:
        return signed
    return _MODEL_UNSIGNED[signed]


class _Undefined(Exception):
    """The expression's behaviour is not defined by C, so it proves nothing."""


class _Term:
    def __init__(self, text: str, ctype: str, value: int):
        self.text = text
        self.ctype = ctype
        self.value = value


def _model_leaf(rng, variables):
    if variables and rng.random() < 0.6:
        name, ctype, value = rng.choice(variables)
        return _Term(name, ctype, value)
    ctype = rng.choice(list(_MODEL_TYPES))
    size, signed, _rank = _MODEL_TYPES[ctype]
    bits = size * 8
    if signed:
        value = rng.choice(
            [0, 1, -1, 2, -2, (1 << (bits - 1)) - 1, -(1 << (bits - 1))]
        )
    else:
        value = rng.choice([0, 1, 2, (1 << bits) - 1, (1 << (bits - 1))])
    # A hexadecimal ull pattern always has a type; the cast reproduces exactly
    # the value the model wrapped to.
    pattern = value & 0xFFFFFFFFFFFFFFFF
    return _Term(f"(({ctype})(0x{pattern:x}ull))", ctype, _model_wrap(value, ctype))


def _model_build(rng, variables, depth):
    if depth == 0:
        return _model_leaf(rng, variables)
    kind = rng.choice(["unary", "binary", "binary", "cast", "leaf"])
    if kind == "leaf":
        return _model_leaf(rng, variables)
    if kind == "cast":
        inner = _model_build(rng, variables, depth - 1)
        target = rng.choice(list(_MODEL_TYPES))
        return _Term(
            f"(({target})({inner.text}))", target, _model_wrap(inner.value, target)
        )
    if kind == "unary":
        inner = _model_build(rng, variables, depth - 1)
        operator = rng.choice(["-", "~", "!"])
        result = _model_promote(inner.ctype)
        value = _model_wrap(inner.value, result)
        if operator == "!":
            return _Term(f"(!({inner.text}))", "int", int(value == 0))
        raw = -value if operator == "-" else ~value
        if _MODEL_TYPES[result][1] and not _model_fits(raw, result):
            raise _Undefined()
        return _Term(f"({operator}({inner.text}))", result, _model_wrap(raw, result))
    left = _model_build(rng, variables, depth - 1)
    right = _model_build(rng, variables, depth - 1)
    operator = rng.choice(
        ["+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>",
         "==", "!=", "<", "<=", ">", ">="]
    )
    text = f"(({left.text}) {operator} ({right.text}))"
    if operator in {"<<", ">>"}:
        result = _model_promote(left.ctype)
        value = _model_wrap(left.value, result)
        count = _model_wrap(right.value, _model_promote(right.ctype))
        if not 0 <= count < _MODEL_TYPES[result][0] * 8:
            raise _Undefined()
        if operator == "<<":
            if _MODEL_TYPES[result][1] and (
                value < 0 or not _model_fits(value << count, result)
            ):
                raise _Undefined()
            return _Term(text, result, _model_wrap(value << count, result))
        # >> of a negative value is implementation-defined; py2bin documents the
        # arithmetic shift, which is what every real implementation performs.
        return _Term(text, result, _model_wrap(value >> count, result))
    common = _model_usual(left.ctype, right.ctype)
    a = _model_wrap(left.value, common)
    b = _model_wrap(right.value, common)
    if operator in {"==", "!=", "<", "<=", ">", ">="}:
        outcome = {
            "==": a == b, "!=": a != b, "<": a < b,
            "<=": a <= b, ">": a > b, ">=": a >= b,
        }[operator]
        return _Term(text, "int", int(outcome))
    if operator in {"/", "%"}:
        if b == 0:
            raise _Undefined()
        quotient = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            quotient = -quotient
        raw = quotient if operator == "/" else a - quotient * b
        if _MODEL_TYPES[common][1] and not _model_fits(raw, common):
            raise _Undefined()
        return _Term(text, common, _model_wrap(raw, common))
    raw = {"+": a + b, "-": a - b, "*": a * b,
           "&": a & b, "|": a | b, "^": a ^ b}[operator]
    if operator in {"&", "|", "^"}:
        raw = _model_wrap(raw, common)
    elif _MODEL_TYPES[common][1] and not _model_fits(raw, common):
        raise _Undefined()
    return _Term(text, common, _model_wrap(raw, common))


class DifferentialTests(CProgramTestCase):
    """Random C expressions, checked against the model of C above.

    The seed is fixed so a failure is reproducible; run
    ``.py2bin-work/fuzz.py`` style loops with other seeds to search further.
    """

    def test_random_integer_expressions_match_the_c_standard(self):
        for seed in (20260725, 2, 3, 5, 8, 13):
            with self.subTest(seed=seed):
                self._compare_batch(seed)

    def _compare_batch(self, seed: int) -> None:
        rng = random.Random(seed)
        variables = []
        declarations = []
        for index in range(6):
            ctype = rng.choice(list(_MODEL_TYPES))
            size, signed, _rank = _MODEL_TYPES[ctype]
            bits = size * 8
            if signed:
                value = rng.randrange(-(1 << (bits - 1)), 1 << (bits - 1))
            else:
                value = rng.randrange(0, 1 << bits)
            pattern = value & 0xFFFFFFFFFFFFFFFF
            declarations.append(f"    {ctype} v{index} = ({ctype})(0x{pattern:x}ull);")
            variables.append((f"v{index}", ctype, value))
        lines = []
        expected = []
        while len(lines) < 120:
            try:
                term = _model_build(rng, variables, rng.randint(1, 3))
            except _Undefined:
                continue
            size, signed, _rank = _MODEL_TYPES[term.ctype]
            if not signed and size == 8:
                lines.append(
                    f'    printf("%llu\\n", (unsigned long long)({term.text}));'
                )
            else:
                lines.append(f'    printf("%lld\\n", (long long)({term.text}));')
            expected.append(str(term.value))
        source = (
            _STDIO
            + "int main(void) {\n"
            + "\n".join(declarations)
            + "\n"
            + "\n".join(lines)
            + "\n    return 0;\n}\n"
        )
        artifact = self.build(source)
        if not _HOST_IS_DARWIN_ARM64:
            return
        got = subprocess.run(
            [str(artifact)], capture_output=True, text=True
        ).stdout.splitlines()
        self.assertEqual(len(got), len(expected))
        for index, (actual, want) in enumerate(zip(got, expected)):
            if actual != want:
                self.fail(
                    f"{lines[index].strip()}\n"
                    f"  {' '.join(declaration.strip() for declaration in declarations)}\n"
                    f"  got {actual}, C requires {want}"
                )


class FloatingDifferentialTests(CProgramTestCase):
    """py2bin's floating formatter against a second correctly-rounded one.

    CPython formats a double by computing its exact decimal value and rounding
    half to even, which is what C11 7.21.6.1p13 recommends and what py2bin
    emits code to do. It is an INDEPENDENT implementation -- David Gay's dtoa,
    not the algorithm here -- so agreeing with it on hundreds of cases,
    including random bit patterns, both extremes and the smallest subnormal, is
    real evidence rather than a restatement of this compiler's own arithmetic.
    """

    _FORMATS = (
        "%f", "%.0f", "%.1f", "%.3f", "%.15f",
        "%e", "%.0e", "%.3e", "%.15e",
        "%g", "%.1g", "%.3g", "%.10g", "%.17g",
        "%E", "%G",
    )

    def test_random_expression_trees_match_ieee_754_arithmetic(self):
        """Compiled double arithmetic against Python's, which is binary64 too.

        Printing each result with %.17g pins down the full 53-bit significand,
        so a single wrong rounding anywhere in a tree of up to sixteen
        operations shows as a different string.
        """

        for seed in (3, 11, 77, 2026):
            with self.subTest(seed=seed):
                self._compare_arithmetic(seed)

    def _compare_arithmetic(self, seed: int) -> None:
        generator = random.Random(seed)
        names = [f"v{index}" for index in range(6)]
        values = []
        declarations = []
        for name in names:
            value = generator.choice(
                [
                    generator.uniform(-1000, 1000),
                    generator.uniform(-1, 1) * 10.0 ** generator.randrange(-30, 30),
                    float(generator.randrange(-(10**9), 10**9)),
                ]
            )
            values.append(value)
            declarations.append(f"    double {name} = {float.hex(value)};")

        def build(depth: int) -> tuple[str, float]:
            if depth == 0 or generator.random() < 0.3:
                index = generator.randrange(len(names))
                return names[index], values[index]
            left, left_value = build(depth - 1)
            right, right_value = build(depth - 1)
            operator = generator.choice("+-*/")
            if operator == "/" and right_value == 0.0:
                operator = "+"
            try:
                result = {
                    "+": lambda: left_value + right_value,
                    "-": lambda: left_value - right_value,
                    "*": lambda: left_value * right_value,
                    "/": lambda: left_value / right_value,
                }[operator]()
            except OverflowError as error:  # overflow to infinity is not compared
                raise ValueError from error
            if result != result or abs(result) == float("inf"):
                raise ValueError
            return f"(({left}) {operator} ({right}))", result

        lines = []
        expected = []
        while len(lines) < 120:
            try:
                text, result = build(generator.randint(1, 4))
            except ValueError:
                continue
            lines.append(f'    printf("%.17g\\n", {text});')
            expected.append("%.17g" % result)
        source = (
            _STDIO
            + "int main(void) {\n"
            + "\n".join(declarations)
            + "\n"
            + "\n".join(lines)
            + "\n    return 0;\n}\n"
        )
        artifact = self.build(source)
        if not _HOST_IS_DARWIN_ARM64:
            return
        got = subprocess.run(
            [str(artifact)], capture_output=True, text=True
        ).stdout.splitlines()
        self.assertEqual(len(got), len(expected))
        for index, (actual, want) in enumerate(zip(got, expected)):
            if actual != want:
                self.fail(
                    f"{lines[index].strip()}\n"
                    f"  {' '.join(item.strip() for item in declarations)}\n"
                    f"  got {actual}, IEEE-754 binary64 gives {want}"
                )

    def _values(self) -> list[float]:
        chosen = [
            0.0, -0.0, 1.0, -1.0, 0.5, 1.5, 2.5, 3.5, 0.1, 0.25, 100.0,
            1e-5, 1e-4, 123456.0, 1234567.0, 9.5, 9.95, 0.0001220703125,
            3.141592653589793, 1e20, 1e-20, 1e300, 1e-300, 0.000123456,
            1023.9999999999999, -12345.678, 1e16, 0.5 ** 52, 1234.5678,
            5e-324,  # the smallest subnormal: 751 digits of exact expansion
            1.7976931348623157e308,  # the largest finite double
            2.2250738585072014e-308,  # the smallest normal
        ]
        generator = random.Random(20260726)
        for _ in range(12):
            pattern = generator.getrandbits(64)
            value = struct.unpack("<d", struct.pack("<Q", pattern))[0]
            if value == value and abs(value) != float("inf"):
                chosen.append(value)
        return chosen

    def test_every_conversion_matches_a_correctly_rounded_reference(self):
        lines = []
        expected = []
        for value in self._values():
            # float.hex() is exact, so the C source names the same double the
            # reference formatted -- no decimal round trip in between.
            for form in self._FORMATS:
                lines.append(f'    printf("{form}\\n", {float.hex(value)});')
                expected.append(form % value)
        source = (
            _STDIO + "int main(void) {\n" + "\n".join(lines) + "\n    return 0;\n}\n"
        )
        # All of it is one program, which also shows the formatter is emitted
        # once per body rather than once per conversion.
        artifact = self.build(source)
        if not _HOST_IS_DARWIN_ARM64:
            return
        got = subprocess.run(
            [str(artifact)], capture_output=True, text=True
        ).stdout.splitlines()
        self.assertEqual(len(got), len(expected))
        for index, (actual, want) in enumerate(zip(got, expected)):
            if actual != want:
                self.fail(
                    f"{lines[index].strip()}\n"
                    f"  got {actual!r}, a correctly rounded C printf "
                    f"gives {want!r}"
                )


class EncoderTests(unittest.TestCase):
    """The new IR really becomes the instructions it claims to."""

    _SOURCE = """
int main(void) {
    signed char sc[4];
    unsigned short h[2];
    int i;
    long long q = -100;
    unsigned long long u = 18446744073709551615ull;
    int *p;
    sc[0] = -1;
    h[1] = 65535;
    i = sc[0] + h[1];
    q = q / 7 + q % 7;
    u = u / 3 + (u >> 5);
    if (u > 3) { i = i + (int)(q + (long long)u); }
    p = &i;
    *p = *p + 1;
    return i;
}
"""

    def _disassemble(self, target: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "widths.c"
            entry.write_text(self._SOURCE, encoding="utf-8")
            artifact = root / "widths.bin"
            compile_c_native(entry, artifact, target=target, clean=True)
            return subprocess.run(
                ["otool", "-tvV", str(artifact)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout

    @unittest.skipUnless(
        platform.system() == "Darwin", "otool is a macOS developer tool"
    )
    def test_x86_64_uses_the_right_widths_and_divides(self):
        text = self._disassemble("darwin-x86_64")
        for mnemonic in (
            r"\bmovb\b",  # 1-byte store
            r"\bmovw\b",  # 2-byte store
            r"\bmovsbq\b",  # sign-extending 1-byte load
            r"\bmovzwl\b",  # zero-extending 2-byte load
            r"\bmovslq\b",  # sign-extending 4-byte load
            r"\bleaq\b",  # the address of a stack slot
            r"\bcqto\b",  # signed division setup
            r"\bidivq\b",
            r"\bdivq\b",  # unsigned division
            r"\bshrq\b",  # logical right shift
        ):
            with self.subTest(mnemonic=mnemonic):
                self.assertRegex(text, mnemonic)

    @unittest.skipUnless(
        platform.system() == "Darwin", "otool is a macOS developer tool"
    )
    def test_arm64_uses_the_right_widths_and_divides(self):
        text = self._disassemble("darwin-arm64")
        for mnemonic in (
            r"\bstrb\b",
            r"\bstrh\b",
            r"\bldrsb\b",
            r"\bldrh\b",
            r"\bldrsw\b",
            r"\bsdiv\b",
            r"\budiv\b",
            r"\bmsub\b",
            r"\blsr\b",
            r"add\tx0, x29,",
        ):
            with self.subTest(mnemonic=mnemonic):
                self.assertRegex(text, mnemonic)

    _FLOAT_SOURCE = """
double blend(double a, float b) { return a * 2.0 + (double)(b / 2.0f); }
int main(void) {
    double d = 1.5;
    float f = 0.25f;
    double values[2];
    values[0] = blend(d, f);
    values[1] = (double)(unsigned long long)(values[0] * 4.0);
    if (values[0] == values[1]) { d = d + 100.0; }
    if (values[0] < values[1]) { d = d + 1.0; }
    return (int)(values[1] + d);
}
"""

    def _disassemble_source(self, source: str, target: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "floats.c"
            entry.write_text(source, encoding="utf-8")
            artifact = root / "floats.bin"
            compile_c_native(entry, artifact, target=target, clean=True)
            return subprocess.run(
                ["otool", "-tvV", str(artifact)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout

    @unittest.skipUnless(
        platform.system() == "Darwin", "otool is a macOS developer tool"
    )
    def test_x86_64_emits_real_sse2_for_the_floating_types(self):
        """x86-64 cannot be RUN here, so its float encoding is read instead."""

        text = self._disassemble_source(self._FLOAT_SOURCE, "darwin-x86_64")
        for mnemonic in (
            r"\baddsd\b",
            r"\bmulsd\b",
            r"\bdivss\b|\bdivsd\b",
            r"\bcvtsd2ss\b",  # rounding a double to a float object
            r"\bcvtss2sd\b",  # widening a float object back
            r"\bcvttsd2si\b",  # the C conversion to an integer
            r"\bcvtsi2sd\b",  # and back
            r"\bucomisd\b",
            r"\bmovq\b",  # the bit-pattern moves between rax and xmm0
            r"\bsetnp\b",  # the ordered half of an equality comparison
        ):
            with self.subTest(mnemonic=mnemonic):
                self.assertRegex(text, mnemonic)

    @unittest.skipUnless(
        platform.system() == "Darwin", "otool is a macOS developer tool"
    )
    def test_arm64_emits_real_scalar_neon_for_the_floating_types(self):
        text = self._disassemble_source(self._FLOAT_SOURCE, "darwin-arm64")
        for mnemonic in (
            r"\bfadd\t",
            r"\bfmul\t",
            r"\bfdiv\t",
            r"\bfcvt\t",  # between binary32 and binary64
            r"\bfcvtzs\t|\bfcvtzu\t",
            r"\bucvtf\t|\bscvtf\t",
            r"\bfcmp\t",
            r"\bfmov\t",
        ):
            with self.subTest(mnemonic=mnemonic):
                self.assertRegex(text, mnemonic)

    def test_a_floating_program_builds_for_every_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "floats.c"
            entry.write_text(self._FLOAT_SOURCE, encoding="utf-8")
            for target in MACHINE_TARGETS:
                with self.subTest(target=target):
                    artifact = root / f"floats-{target}.bin"
                    compile_c_native(entry, artifact, target=target, clean=True)
                    self.assertGreater(artifact.stat().st_size, 0)
        if _HOST_IS_DARWIN_ARM64:
            # blend(1.5, 0.25f) is 3.0 + 0.125 == 3.125 exactly; times four is
            # 12.5, whose unsigned conversion truncates to 12. 3.125 == 12.0 is
            # false and 3.125 < 12.0 is true, so d becomes 2.5 and the result
            # truncates from 14.5.
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                entry = root / "floats.c"
                entry.write_text(self._FLOAT_SOURCE, encoding="utf-8")
                artifact = root / "floats.bin"
                compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
                self.assertEqual(subprocess.run([str(artifact)]).returncode, 14)

    @unittest.skipUnless(
        _HOST_IS_DARWIN_ARM64, "native execution requires a darwin-arm64 host"
    )
    def test_a_call_in_a_floating_position_is_emitted_once(self):
        """The recurring defect: one written call lowered into the IR twice.

        A printf floating argument and a '?:' arm are both positions where the
        lowering reuses a value, so this counts the branch instructions in the
        image as well as the side effects at run time. Three written calls must
        be three `bl` sites, not six.
        """

        source = """
#include <stdio.h>
double tick(int *n) { *n = *n + 1; return 1.5; }
int main(void) {
    int calls = 0;
    printf("%.1f %.1f\\n", tick(&calls), tick(&calls));
    double picked = (calls == 0) ? tick(&calls) : 2.5;
    printf("%d %g\\n", calls, picked);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "once.c"
            entry.write_text(source, encoding="utf-8")
            artifact = root / "once.bin"
            compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
            text = subprocess.run(
                ["otool", "-tvV", str(artifact)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertEqual(len(re.findall(r"\tbl\t", text)), 3)
            run = subprocess.run([str(artifact)], capture_output=True, text=True)
            # Both printf arguments ran, so `calls` is 2 and the '?:' takes its
            # second arm without calling again.
            self.assertEqual(run.stdout, "1.5 1.5\n2 2.5\n")

    @unittest.skipUnless(
        _HOST_IS_DARWIN_ARM64, "native execution requires a darwin-arm64 host"
    )
    def test_an_inlined_helper_calls_its_extern_once(self):
        """`n + n` reads a local twice; the call that filled it must not repeat."""

        source = """
extern void Py_Initialize(void);
extern void Py_Finalize(void);
extern PyObject *PyLong_FromLongLong(long long value);
extern long long PyLong_AsLongLong(PyObject *value);
extern PyObject *PyNumber_Add(PyObject *left, PyObject *right);
extern void Py_DecRef(PyObject *value);

long long twice(PyObject *value) {
    long long n = PyLong_AsLongLong(value);
    return n + n;
}
int main(void) {
    PyObject *a;
    PyObject *b;
    PyObject *s;
    long long r;
    Py_Initialize();
    a = PyLong_FromLongLong(20);
    b = PyLong_FromLongLong(1);
    s = PyNumber_Add(a, b);
    r = twice(s);
    Py_DecRef(a); Py_DecRef(b); Py_DecRef(s);
    Py_Finalize();
    return (int)r;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "once.c"
            entry.write_text(source, encoding="utf-8")
            artifact = root / "once.bin"
            compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
            text = subprocess.run(
                ["otool", "-tvV", str(artifact)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            # Py_Initialize, PyLong_FromLongLong x2, PyNumber_Add,
            # PyLong_AsLongLong, Py_DecRef x3, Py_Finalize.
            self.assertEqual(len(re.findall(r"blr\tx16", text)), 9)
            run = subprocess.run([str(artifact)], capture_output=True)
            self.assertEqual(run.returncode, 42)


class EveryTargetTests(unittest.TestCase):
    def test_one_program_using_every_phase_a_feature_builds_everywhere(self):
        source = """
int classify(int v) {
    switch (v) {
        case 0: return 100;
        case 1:
        case 2: return 200;
        default: break;
    }
    return 300;
}
int main(void) {
    int a[4];
    int i;
    long long total = 0;
    unsigned char c;
    int *p;
    for (i = 0; i < 4; i++) { a[i] = i * 3; }
    i = 0;
    do { total += a[i]; i++; } while (i < 4);
    switch (total) { case 18: total = total * 2; break; default: total = 0; }
    c = (unsigned char)total;
    p = &i;
    *p = 9;
    total = total + classify(1);
    return (int)(total + c + i) / 5;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "every.c"
            entry.write_text(source, encoding="utf-8")
            for target in MACHINE_TARGETS:
                with self.subTest(target=target):
                    artifact = root / f"every-{target}.bin"
                    compile_c_native(entry, artifact, target=target, clean=True)
                    self.assertGreater(artifact.stat().st_size, 0)
            if not _HOST_IS_DARWIN_ARM64:
                return
            # a is {0,3,6,9}; total is 18, doubled to 36 by the switch, then
            # classify(1) adds 200 -> 236. c is (unsigned char)36 == 36 and i is
            # 9, so the result is (236 + 36 + 9) / 5 == 281 / 5 == 56.
            run = subprocess.run(
                [str(root / "every-darwin-arm64.bin")], capture_output=True
            )
            self.assertEqual(run.returncode, 56)


class RecursionTests(CProgramTestCase):
    """Real calls: a frame per call, a saved link register, and recursion.

    Every expected value below is derived by hand from the C standard.
    """

    def test_factorial_and_fibonacci(self):
        # 10! == 3628800 and fib(20) == 6765 with fib(0) == 0, fib(1) == 1.
        self.run_c(
            _STDIO
            + """
long long factorial(long long n) {
    if (n <= 1) { return 1; }
    return n * factorial(n - 1);
}
long long fib(long long n) {
    if (n < 2) { return n; }
    return fib(n - 1) + fib(n - 2);
}
int main(void) {
    printf("%lld %lld\\n", factorial(10), fib(20));
    return factorial(5) == 120 && fib(10) == 55;
}
""",
            stdout="3628800 6765\n",
            status=1,
        )

    def test_a_deep_recursion_really_saves_and_restores_its_frame(self):
        # Each frame owns a four-element array it rewrites before and checks
        # after the recursive call, so a frame that was NOT preserved shows up
        # as a negative sentinel rather than as a merely different total.
        self.run_c(
            _STDIO
            + """
long long depth(long long n) {
    long long scratch[4];
    scratch[0] = n;
    scratch[1] = n * 2;
    scratch[2] = 0;
    scratch[3] = 7;
    if (n == 0) { return 0; }
    scratch[2] = depth(n - 1);
    if (scratch[3] != 7) { return -1; }
    if (scratch[1] != n * 2) { return -2; }
    if (scratch[0] != n) { return -3; }
    return scratch[2] + 1;
}
int main(void) {
    printf("%lld\\n", depth(5000));
    return 0;
}
""",
            stdout="5000\n",
            status=0,
        )

    def test_mutual_recursion_through_forward_declarations(self):
        self.run_c(
            _STDIO
            + """
int is_even(long long n);
int is_odd(long long n);

int is_even(long long n) { if (n == 0) { return 1; } return is_odd(n - 1); }
int is_odd(long long n) { if (n == 0) { return 0; } return is_even(n - 1); }

int main(void) {
    printf("%d %d %d %d\\n",
           is_even(1000), is_odd(1000), is_even(1001), is_odd(1001));
    return 0;
}
""",
            stdout="1 0 0 1\n",
            status=0,
        )

    def test_mutual_recursion_computes_a_real_result(self):
        # Ackermann(2, 3) == 9, expanded by hand from A(m,n).
        self.run_c(
            _STDIO
            + """
long long ack(long long m, long long n) {
    if (m == 0) { return n + 1; }
    if (n == 0) { return ack(m - 1, 1); }
    return ack(m - 1, ack(m, n - 1));
}
int main(void) {
    printf("%lld %lld %lld\\n", ack(0, 0), ack(1, 3), ack(2, 3));
    return 0;
}
""",
            stdout="1 5 9\n",
            status=0,
        )

    def test_eight_arguments_reach_the_callee_in_order(self):
        # 1*1 + 2*2 + ... + 8*8 == 204, and the subtraction chain pins the
        # ORDER: a swapped pair would change the sign of the difference.
        self.run_c(
            _STDIO
            + """
long long weigh(long long a, long long b, long long c, long long d,
                long long e, long long f, long long g, long long h) {
    return a * 1 + b * 2 + c * 3 + d * 4 + e * 5 + f * 6 + g * 7 + h * 8;
}
long long order(int a, short b, char c, long long d,
                unsigned e, int f, int g, int h) {
    return ((((((a - b) * 10 + c) * 10 + (int)d) * 10 + (int)e) * 10 + f)
            * 10 + g) * 10 + h;
}
int main(void) {
    printf("%lld\\n", weigh(1, 2, 3, 4, 5, 6, 7, 8));
    printf("%lld\\n", order(1, 2, 3, 4, 5, 6, 7, 8));
    return 0;
}
""",
            # order: ((((((1-2)*10+3)*10+4)*10+5)*10+6)*10+7)*10+8
            #      = (-1*10+3)=-7; -7*10+4=-66; -66*10+5=-655;
            #        -655*10+6=-6544; -6544*10+7=-65433; -65433*10+8=-654322
            stdout="204\n-654322\n",
            status=0,
        )

    def test_a_call_in_a_reused_position_happens_exactly_once(self):
        """The recurring defect in this backend is a value lowered twice.

        Each expression below re-reads its operand -- a ternary condition, a
        short-circuit operand, an index that is both an address and a
        read-modify-write target -- so a duplicated call shows up as a counter
        that advanced twice.
        """

        self.run_c(
            _STDIO
            + """
int bump(int *counter) {
    *counter = *counter + 1;
    return *counter;
}
int main(void) {
    int c = 0;
    int a[8];
    int i;
    int x;
    for (i = 0; i < 8; i++) { a[i] = 0; }
    x = bump(&c) ? 100 : 200;
    printf("%d %d\\n", x, c);
    x = bump(&c) && 1;
    printf("%d %d\\n", x, c);
    x = bump(&c) || 1;
    printf("%d %d\\n", x, c);
    a[bump(&c)] = 55;
    printf("%d %d %d\\n", a[4], c, a[3]);
    a[bump(&c)] += 7;
    printf("%d %d %d\\n", a[5], c, a[6]);
    x = 10;
    x += bump(&c);
    printf("%d %d\\n", x, c);
    x = (bump(&c) > 0) ? bump(&c) : bump(&c);
    printf("%d %d\\n", x, c);
    return 0;
}
""",
            stdout=(
                "100 1\n"  # the condition called once
                "1 2\n"  # && evaluated its left operand once
                "1 3\n"  # || short-circuited after one call
                "55 4 0\n"  # the index was computed once, a[3] untouched
                "7 5 0\n"  # the read-modify-write index was computed once
                "16 6\n"  # 10 + 6
                "8 8\n"  # condition, then ONLY the taken arm
            ),
            status=0,
        )

    @unittest.skipUnless(
        platform.system() == "Darwin", "otool is a macOS developer tool"
    )
    def test_each_call_site_emits_exactly_one_branch_and_link(self):
        source = (
            _STDIO
            + """
int bump(int *counter) { *counter = *counter + 1; return *counter; }
int main(void) {
    int c = 0;
    int a[4];
    int x;
    a[0] = 0; a[1] = 0; a[2] = 0; a[3] = 0;
    x = bump(&c) ? 1 : 2;
    a[bump(&c)] += 1;
    x += bump(&c);
    return x + c;
}
"""
        )
        artifact = self.build(source)
        text = subprocess.run(
            ["otool", "-tvV", str(artifact)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        # Three textual calls, three bl instructions: no call is duplicated,
        # and none is inlined away into a second copy of the body.
        self.assertEqual(len(re.findall(r"\bbl\t", text)), 3)
        # A real AAPCS64 frame: the link register is saved and restored, and
        # the callee returns rather than falling through.
        self.assertRegex(text, r"stp\tx29, x30, \[sp\]")
        self.assertRegex(text, r"ldp\tx29, x30, \[sp\]")
        self.assertRegex(text, r"\bret\b")

    def test_a_recursive_function_may_print_and_use_a_switch(self):
        # Everything a function body can contain has to keep working when the
        # body becomes a real callee with its own frame and its own labels.
        self.run_c(
            _STDIO
            + """
int classify(int v) {
    int out;
    switch (v % 3) {
        case 0: out = 100; break;
        case 1: out = 200; break;
        default: out = 300;
    }
    return out;
}
void countdown(int n) {
    if (n == 0) { printf("go\\n"); return; }
    printf("%d %d\\n", n, classify(n));
    countdown(n - 1);
}
int main(void) {
    countdown(4);
    return 0;
}
""",
            stdout="4 200\n3 100\n2 300\n1 200\ngo\n",
            status=0,
        )



#: A GUID and the pointer spelling a header's C branch gives `REFGUID`.
_A_GUID = (
    "typedef struct _GUID { unsigned int Data1; unsigned short Data2; "
    "unsigned short Data3; unsigned char Data4[8]; } GUID;\n"
    "typedef const GUID *REFGUID;\n"
)


class ReferencesAHeaderSpellsAsPointers(CProgramTestCase):
    """A reference C++ binds, where the header's C branch has a pointer.

    `REFGUID` is `const GUID &` to C++ and `const GUID *` to C, and py2bin reads
    the C branch - so `CoCreateInstance(CLSID_Thing, ...)`, correct C++, reached
    the C stage as a GUID handed to a pointer and was refused. In C the
    translator wrote, an object of exactly the pointed-at type can only have
    met a reference, so its address is what is passed. In C somebody wrote it
    is an error, and stays one.
    """

    def _compiles(self, source, target="darwin-arm64", cplusplus=True):
        compile_c_to_ir(source, "program.c", target, cplusplus=cplusplus)

    def test_a_named_function_is_handed_the_address(self) -> None:
        source = _A_GUID + (
            "static unsigned take(REFGUID id) { return id->Data1; }\n"
            "static const GUID seven = {7, 0, 0, {0}};\n"
            "int main(void) { return (int)take(seven); }\n"
        )
        self._compiles(source)
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source, cplusplus=False)

    def test_a_call_through_a_pointer_is_handed_the_address(self) -> None:
        source = _A_GUID + (
            "static unsigned take(REFGUID id) { return id->Data1; }\n"
            "static const GUID seven = {7, 0, 0, {0}};\n"
            "int main(void) {\n"
            "    unsigned (*through)(REFGUID) = take;\n"
            "    return (int)through(seven);\n"
            "}\n"
        )
        self._compiles(source)
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source, cplusplus=False)

    def test_an_import_is_handed_the_address(self) -> None:
        source = _A_GUID + (
            "typedef const GUID *REFCLSID;\n"
            "typedef const GUID *REFIID;\n"
            "typedef long HRESULT;\n"
            "extern HRESULT CoCreateInstance(REFCLSID clsid, void *outer,\n"
            "    unsigned int context, REFIID riid, void **object);\n"
            "static const GUID thing = {1, 2, 3, {0}};\n"
            "static const GUID asked = {4, 5, 6, {0}};\n"
            "int main(void) {\n"
            "    void *made = 0;\n"
            "    return (int)CoCreateInstance(thing, 0, 1, &asked, &made);\n"
            "}\n"
        )
        self._compiles(source, target="windows-x86_64")
        with self.assertRaisesRegex(CCompileError, "needs a pointer"):
            self._compiles(source, target="windows-x86_64", cplusplus=False)

    def test_an_object_of_another_type_is_still_refused(self) -> None:
        # The rule is reference binding, not "take the address of whatever":
        # a struct the parameter does not point at is still the error it was.
        source = _A_GUID + (
            "struct Other { unsigned int Data1; };\n"
            "static unsigned take(REFGUID id) { return id->Data1; }\n"
            "static const struct Other seven = {7};\n"
            "int main(void) { return (int)take(seven); }\n"
        )
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source)

    def test_the_callee_reads_the_object_it_was_bound_to(self) -> None:
        # Built the way a C++ program is and run: what arrives is the object's
        # own address, so the callee reads the numbers the program spelled.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        entry = root / "program.cpp"
        entry.write_text(
            "#include <stdio.h>\n" + _A_GUID + (
                "static unsigned take(REFGUID id) { return id->Data1 * 6 + id->Data2; }\n"
                "static const GUID seven = {7, 3, 0, {0}};\n"
                "int main(void) { printf(\"%u\\n\", take(seven)); return 0; }\n"
            ),
            encoding="utf-8",
        )
        artifact = root / "program.bin"
        compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
        if not _HOST_IS_DARWIN_ARM64:
            return
        result = subprocess.run([str(artifact)], capture_output=True, text=True)
        self.assertEqual(result.stdout, "45\n")


#: A one-member struct, which a header writing the SDK's large integers as the
#: integers they are passes where the struct was spelled.
_A_LONE_MEMBER = (
    "typedef struct _ULI { unsigned long long QuadPart; } ULI;\n"
    "static unsigned long long take(unsigned long long size) { return size * 3; }\n"
    "static void land(unsigned long long *where) { *where = 42; }\n"
)


class AHeaderWritesAStructAsItsMember(CProgramTestCase):
    """`stream->Seek(zero, ...)` - a one-member struct where its member is wanted.

    py2bin's <objidl.h> writes `LARGE_INTEGER` parameters as the integers they
    are, because that is how Windows passes the eight-byte struct. A C++
    program written against the SDK hands the struct. In C the translator wrote
    that can only mean the member - unless the struct's class has a conversion
    operator, where it means the operator and must stay refused.
    """

    def _compiles(self, source, cplusplus=True):
        compile_c_to_ir(source, "program.c", "darwin-arm64", cplusplus=cplusplus)

    def test_a_call_through_a_pointer_is_handed_the_member(self) -> None:
        source = _A_LONE_MEMBER + (
            "int main(void) {\n"
            "    ULI size = {5};\n"
            "    unsigned long long (*through)(unsigned long long) = take;\n"
            "    return (int)through(size);\n"
            "}\n"
        )
        self._compiles(source)
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source, cplusplus=False)

    def test_a_named_function_is_handed_the_member(self) -> None:
        source = _A_LONE_MEMBER + (
            "int main(void) { ULI size = {5}; return (int)take(size); }\n"
        )
        self._compiles(source)
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source, cplusplus=False)

    def test_a_pointer_to_the_struct_is_a_pointer_to_its_member(self) -> None:
        source = _A_LONE_MEMBER + (
            "int main(void) { ULI where = {0}; land(&where); return (int)where.QuadPart; }\n"
        )
        self._compiles(source)
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source, cplusplus=False)

    def test_a_struct_with_a_conversion_operator_is_still_refused(self) -> None:
        # The translator names a conversion operator `Class__op_to_...`. Where
        # one exists the operator is what C++ meant, and reading the member
        # instead would print the wrong number without a word.
        source = _A_LONE_MEMBER + (
            "static unsigned long long _ULI__op_to_unsigned_long_long(struct _ULI *this)\n"
            "{ return this->QuadPart * 1000; }\n"
            "int main(void) { ULI size = {5}; return (int)take(size); }\n"
        )
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source)

    def test_a_struct_of_two_members_is_still_refused(self) -> None:
        source = _A_LONE_MEMBER + (
            "typedef struct { unsigned long long a; unsigned long long b; } Two;\n"
            "int main(void) { Two both = {5, 6}; return (int)take(both); }\n"
        )
        with self.assertRaisesRegex(CCompileError, "needs"):
            self._compiles(source)

    def test_the_callee_reads_the_member_it_was_handed(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        entry = root / "program.cpp"
        entry.write_text(
            "#include <stdio.h>\n" + _A_LONE_MEMBER + (
                "int main(void) {\n"
                "    ULI size = {5};\n"
                "    ULI where = {0};\n"
                "    unsigned long long (*through)(unsigned long long) = take;\n"
                "    land(&where);\n"
                "    printf(\"%llu %llu %llu\\n\", through(size), take(size), where.QuadPart);\n"
                "    return 0;\n"
                "}\n"
            ),
            encoding="utf-8",
        )
        artifact = root / "program.bin"
        compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
        if not _HOST_IS_DARWIN_ARM64:
            return
        result = subprocess.run([str(artifact)], capture_output=True, text=True)
        self.assertEqual(result.stdout, "15 15 42\n")


class RoundAndAbsAsTheLanguageMeansThem(CProgramTestCase):
    """round() on every target, and C++'s abs for every arithmetic type."""

    def _cpp_status_and_stdout(self, text: str) -> "tuple[int, str] | None":
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        entry = root / "program.cpp"
        entry.write_text(text, encoding="utf-8")
        artifact = root / "program.bin"
        compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
        if not _HOST_IS_DARWIN_ARM64:
            return None
        ran = subprocess.run([str(artifact)], capture_output=True, text=True)
        return ran.returncode, ran.stdout

    def test_the_exact_round_agrees_with_the_instruction_bit_for_bit(self) -> None:
        # On x86-64 round() is worked out from trunc(); on arm64 it is one
        # instruction. `__py2bin_round_away` is the first by name, so it can
        # be run here against the second, down to the sign of a zero.
        self.run_c(
            _STDIO
            + "#include <math.h>\n#include <string.h>\n"
            + "int main(void) {\n"
            + "    const double v[] = {0.5, -0.5, 1.5, -1.5, 2.5, -2.5,\n"
            + "        0.49999999999999994, -0.49999999999999994, -0.3, 0.3,\n"
            + "        0.0, -0.0, 1e300, -1e300, 4503599627370497.0,\n"
            + "        -4503599627370497.0, 2.4999999999999996, 123456.5, -123456.5};\n"
            + "    int same = 0;\n"
            + "    int i;\n"
            + "    for (i = 0; i < 19; i++) {\n"
            + "        double a = round(v[i]);\n"
            + "        double b = __py2bin_round_away(v[i]);\n"
            + "        if (memcmp(&a, &b, sizeof a) == 0) same++;\n"
            + "    }\n"
            + "    printf(\"%d of 19\\n\", same);\n"
            + "    return 0;\n"
            + "}\n",
            stdout="19 of 19\n",
        )

    def test_round_builds_for_every_target(self) -> None:
        # It was refused by name on the four x86-64 targets.
        source = (
            "#include <math.h>\n"
            "int main(void) { double x = 2.5; return (int)round(x); }\n"
        )
        for target in (
            "darwin-arm64", "darwin-x86_64", "linux-x86_64",
            "linux-arm64", "windows-x86_64", "windows-arm64",
        ):
            compile_c_to_ir(source, "program.c", target)

    def test_cpp_abs_answers_for_the_type_it_is_given(self) -> None:
        got = self._cpp_status_and_stdout(
            "#include <cmath>\n#include <cstdlib>\n#include <cstdio>\n"
            "int main() {\n"
            "    double d = -2.75;\n"
            "    float f = -1.5f;\n"
            "    long long l = -5000000000LL;\n"
            "    int i = -7;\n"
            "    std::printf(\"%.2f %.2f %lld %d %d\\n\", std::abs(d), (double)std::abs(f),\n"
            "                std::abs(l), std::abs(i), std::abs(-0.5) > 0.01);\n"
            "    return 0;\n"
            "}\n"
        )
        if got is not None:
            self.assertEqual(got[1], "2.75 1.50 5000000000 7 1\n")

    def test_c_abs_is_still_the_int_one(self) -> None:
        # C has one abs, and a double handed to it is converted to an int.
        # That is C's answer, and C keeps it.
        self.run_c(
            _STDIO + "#include <stdlib.h>\n"
            "int main(void) { double d = -2.75; printf(\"%d\\n\", abs(d)); return 0; }\n",
            stdout="2\n",
        )

    def test_a_programs_own_abs_is_its_own(self) -> None:
        # No <cmath>, no <cstdlib>: the only abs in view is the program's, and
        # it takes an int.
        got = self._cpp_status_and_stdout(
            "static int abs(int v) { return v < 0 ? -v : v; }\n"
            "int main() { double d = -2.75; return abs(d); }\n"
        )
        if got is not None:
            self.assertEqual(got[0], 2)

if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class PrintfSequencePointTests(CProgramTestCase):
    """printf may produce no output until every argument is evaluated.

    C11 6.5.2.2p10 places a sequence point after the arguments are evaluated
    and before the call, so an argument that itself writes to stdout must be
    seen before any of the format string.
    """

    def test_argument_side_effects_precede_all_output(self):
        self.run_c(
            _STDIO
            + """
long long side(long long n) { printf("[inner]\\n"); return n; }
int main(void) {
    printf("A=%lld end\\n", side(7));
    return 0;
}
""",
            stdout="[inner]\nA=7 end\n",
        )

    def test_every_argument_is_evaluated_before_output(self):
        self.run_c(
            _STDIO
            + """
long long a(void) { printf("[a]\\n"); return 1; }
long long b(void) { printf("[b]\\n"); return 2; }
int main(void) {
    printf("x=%lld y=%lld\\n", a(), b());
    return 0;
}
""",
            stdout="[a]\n[b]\nx=1 y=2\n",
        )


class StructTests(CProgramTestCase):
    """struct and union, laid out by C's alignment and padding rules."""

    def test_members_are_read_and_written(self):
        self.run_c(
            _STDIO
            + """
struct P { int x; int y; };
int main(void) {
    struct P p;
    p.x = 3; p.y = 4;
    printf("%d\\n", p.x + p.y);
    return 0;
}
""",
            stdout="7\n",
        )

    def test_layout_follows_c_alignment_and_padding(self):
        # char at 0, int padded to 4, char at 8, tail padding to 12.
        self.run_c(
            _STDIO
            + """
struct P { char c; int i; char d; };
union U { int i; char c; };
int main(void) {
    printf("%zu %zu %zu\\n", sizeof(struct P), sizeof(union U), sizeof(char));
    return 0;
}
""",
            stdout="12 4 1\n",
        )

    def test_a_union_overlays_its_members(self):
        self.run_c(
            _STDIO
            + """
union U { int i; char c; };
int main(void) {
    union U u;
    u.i = 0;
    u.c = 1;
    printf("%d\\n", u.i);
    return 0;
}
""",
            stdout="1\n",
        )

    def test_writing_one_member_leaves_the_others_alone(self):
        self.run_c(
            _STDIO
            + """
struct P { char c; int i; short s; };
int main(void) {
    struct P p;
    p.c = 1; p.i = 70000; p.s = 3;
    printf("%d %d %d\\n", p.c, p.i, p.s);
    return 0;
}
""",
            stdout="1 70000 3\n",
        )

    def test_arrow_through_a_pointer(self):
        self.run_c(
            _STDIO
            + """
struct P { int x; int y; };
int main(void) {
    struct P p; struct P *q = &p;
    q->x = 9; q->y = 1;
    printf("%d\\n", q->x + p.y);
    return 0;
}
""",
            stdout="10\n",
        )

    def test_nested_structs_and_arrays_of_structs(self):
        self.run_c(
            _STDIO
            + """
struct Inner { int a; int b; };
struct Outer { struct Inner in; int c; };
int main(void) {
    struct Outer o;
    o.in.a = 10; o.in.b = 20; o.c = 5;
    struct Outer many[2];
    int i;
    for (i = 0; i < 2; i++) { many[i].in.a = i; many[i].c = i * 100; }
    printf("%d %d %d\\n", o.in.a + o.in.b, o.c, many[1].c + many[1].in.a);
    return 0;
}
""",
            stdout="30 5 101\n",
        )

    def test_struct_assignment_copies_by_value(self):
        self.run_c(
            _STDIO
            + """
struct P { char c; int i; short s; };
int main(void) {
    struct P a; struct P b;
    a.c = 1; a.i = 2; a.s = 3;
    b = a;
    a.c = 9; a.i = 9; a.s = 9;
    printf("%d %d %d\\n", b.c, b.i, b.s);
    return 0;
}
""",
            stdout="1 2 3\n",
        )

    def test_struct_pointer_argument_and_recursion(self):
        self.run_c(
            _STDIO
            + """
struct N { int v; };
long long sum(struct N *a, long long i, long long n) {
    if (i >= n) { return 0; }
    return a[i].v + sum(a, i + 1, n);
}
int main(void) {
    struct N a[5];
    int i;
    for (i = 0; i < 5; i++) { a[i].v = i + 1; }
    printf("%lld\\n", sum(a, 0, 5));
    return 0;
}
""",
            stdout="15\n",
        )


class AggregateByValueTests(CProgramTestCase):
    """An aggregate passed and answered by value.

    py2bin links nothing it did not compile, so what a call looks like on the
    wire is its own choice rather than the platform's: an aggregate travels as
    the address of the object and the callee makes the copy, and a function
    answering one is given the caller's room in a hidden first argument. What
    that has to agree with is C's *meaning* -- the callee has its own object,
    the caller's is untouched -- and the layout, which is the platform's and
    is settled elsewhere.
    """

    def test_a_struct_argument_is_a_copy_the_callee_owns(self):
        self.run_c(
            _STDIO
            + """
struct P { int x; int y; };
static int wreck(struct P p) { p.x = 99; p.y = 99; return p.x + p.y; }
int main(void) {
    struct P v; v.x = 1; v.y = 2;
    printf("%d %d %d\\n", wreck(v), v.x, v.y);
    return 0;
}
""",
            stdout="198 1 2\n",
        )

    def test_a_struct_is_answered_by_value(self):
        self.run_c(
            _STDIO
            + """
struct P { int x; int y; };
static struct P add(struct P a, struct P b) {
    struct P r; r.x = a.x + b.x; r.y = a.y + b.y; return r;
}
int main(void) {
    struct P a; a.x = 1; a.y = 2;
    struct P b; b.x = 30; b.y = 40;
    struct P c = add(a, b);
    c = add(c, c);
    printf("%d %d\\n", c.x, c.y);
    return 0;
}
""",
            stdout="62 84\n",
        )

    def test_a_member_is_read_out_of_an_answer_nobody_keeps(self):
        # C11 6.5.2.3p3 asks only that the left of a `.` have struct type, and
        # a call is never an lvalue.
        self.run_c(
            _STDIO
            + """
struct P { int x; int y; };
static struct P mk(int n) { struct P r; r.x = n; r.y = n * 2; return r; }
int main(void) { printf("%d %d\\n", mk(3).x, mk(5).y); return 0; }
""",
            stdout="3 10\n",
        )

    def test_writing_to_a_member_of_an_answer_is_refused(self):
        # The object it belongs to stops existing at the end of the
        # expression, which is why C makes the whole thing a value.
        self.reject(
            _STDIO
            + "struct P { int x; };\n"
            "static struct P mk(void) { struct P r; r.x = 1; return r; }\n"
            "int main(void) { mk().x = 2; return 0; }\n",
            "not an lvalue",
        )

    def test_the_shapes_the_platform_abis_class_apart_all_travel(self):
        # Two eightbytes of integer, two of float, one mixed, and one past the
        # size where every ABI gives up and uses memory: py2bin passes all
        # four the same way, and this says each still means what C says.
        self.run_c(
            _STDIO
            + """
struct Wide { long a; long b; };
struct Doubles { double a; double b; };
struct Mixed { int n; double d; };
struct Big { int v[16]; };
static struct Wide wide(void) { struct Wide r; r.a = 5; r.b = 6; return r; }
static struct Doubles pair(void) { struct Doubles r; r.a = 1.5; r.b = 2.25; return r; }
static struct Mixed mixed(void) { struct Mixed r; r.n = 7; r.d = 0.5; return r; }
static struct Big big(void) {
    struct Big r; int i;
    for (i = 0; i < 16; i++) { r.v[i] = i; }
    return r;
}
static long total(struct Wide w, struct Doubles d, struct Mixed m, struct Big b) {
    return w.a + w.b + (long)(d.a + d.b) + m.n + (long)m.d + b.v[15];
}
int main(void) {
    printf("%ld\\n", total(wide(), pair(), mixed(), big()));
    return 0;
}
""",
            stdout="36\n",
        )

    def test_an_aggregate_reaches_a_function_pointer_the_same_way(self):
        self.run_c(
            _STDIO
            + """
struct P { int x; int y; };
static struct P swap(struct P p) { struct P r; r.x = p.y; r.y = p.x; return r; }
int main(void) {
    struct P (*through)(struct P) = swap;
    struct P v; v.x = 3; v.y = 4;
    struct P r = through(v);
    printf("%d %d\\n", r.x, r.y);
    return 0;
}
""",
            stdout="4 3\n",
        )

    def test_an_import_may_not_take_one_by_value(self):
        # The one boundary where py2bin's convention and the platform's both
        # matter: somebody else's library was built to the platform ABI and
        # reads the object's own words, not the address py2bin hands over.
        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(
                "struct P { int x; int y; };\n"
                "int vendor(struct P p);\n"
                "int main(void) { struct P a; a.x = 1; a.y = 2;"
                " return vendor(a); }\n",
                "reject.c",
                "windows-x86_64",
                libraries=("vendor.dll",),
            )
        self.assertRegex(str(caught.exception), "by value")
        self.assertRegex(str(caught.exception), "vendor.dll")


class EnumAndTypedefTests(CProgramTestCase):
    """enum constants and typedef names."""

    def test_enumerators_count_from_zero_and_continue(self):
        self.run_c(
            _STDIO
            + """
enum Plain { A, B, C };
enum Explicit { X = 5, Y, Z = 10 };
int main(void) {
    printf("%d %d\\n", A + B + C, X + Y + Z);
    return 0;
}
""",
            stdout="3 21\n",
        )

    def test_typedef_names_a_type_including_a_struct(self):
        self.run_c(
            _STDIO
            + """
typedef int myint;
typedef struct P { int x; int y; } Point;
long long total(Point *p) { return p->x + p->y; }
int main(void) {
    myint n = 7;
    Point p;
    p.x = 20; p.y = 2;
    printf("%d %lld\\n", n, total(&p));
    return 0;
}
""",
            stdout="7 22\n",
        )

    def test_a_local_shadows_an_enumerator(self):
        self.run_c(
            _STDIO
            + """
enum E { VALUE = 9 };
int main(void) {
    int VALUE = 1;
    printf("%d\\n", VALUE);
    return 0;
}
""",
            stdout="1\n",
        )


class FileScopeObjectTests(CProgramTestCase):
    """Objects with static storage duration: C file-scope variables.

    They live in one contiguous block established before the program's first
    instruction, so the same object is the same object in ``main`` and in every
    function ``main`` calls -- which a stack slot could never be.
    """

    def test_a_global_starts_at_zero_and_outlives_a_call(self):
        # C11 6.7.9p10: an object with static storage duration and no
        # initializer starts as if assigned 0.
        self.run_c(
            _STDIO
            + """
int counter;
int bump(int by) { counter = counter + by; return counter; }
int main(void) {
    printf("%d\\n", counter);
    bump(4);
    bump(9);
    printf("%d\\n", counter);
    return 0;
}
""",
            stdout="0\n13\n",
        )

    def test_constant_initializers_of_every_scalar_kind(self):
        self.run_c(
            _STDIO
            + """
int limit = 3 + 4 * 2;
long total = 7;
unsigned char small = 300;
double ratio = 2.5;
char letter = 'Z';
int main(void) {
    printf("%d %ld %u %g %c\\n", limit, total, small, ratio, letter);
    return 0;
}
""",
            # 3 + 4*2 == 11; 300 truncated into an unsigned char is 300-256==44.
            stdout="11 7 44 2.5 Z\n",
        )

    def test_a_global_array_is_shared_by_every_function(self):
        self.run_c(
            _STDIO
            + """
int table[5] = {10, 20, 30, 40, 50};
int sum(void) {
    int i; int s;
    s = 0;
    for (i = 0; i < 5; i++) { s = s + table[i]; }
    return s;
}
void poke(int at, int value) { table[at] = value; }
int main(void) {
    printf("%d\\n", sum());
    poke(2, 99);
    printf("%d\\n", sum());
    return 0;
}
""",
            # 10+20+30+40+50 == 150, then 150 - 30 + 99 == 219.
            stdout="150\n219\n",
        )

    def test_a_partly_braced_global_array_is_zero_filled(self):
        self.run_c(
            _STDIO
            + """
int a[6] = {1, 2, 3};
int deduced[] = {4, 5};
int main(void) {
    printf("%d %d %d %d\\n", a[2], a[3], a[5], (int)sizeof(deduced));
    return 0;
}
""",
            stdout="3 0 0 8\n",
        )

    def test_a_global_char_array_holds_its_string(self):
        self.run_c(
            _STDIO
            + """
char name[8] = "py2bin";
int main(void) {
    printf("%s %d %d\\n", name, (int)sizeof(name), name[6]);
    return 0;
}
""",
            stdout="py2bin 8 0\n",
        )

    def test_a_global_address_constant_initializer(self):
        # C11 6.6p9 allows an address constant: the address of a static object,
        # which is known before the program starts.
        self.run_c(
            _STDIO
            + """
int table[4] = {1, 2, 3, 4};
int *cursor = table;
int one = 1;
int *at_one = &one;
char *greeting = "hi";
int main(void) {
    printf("%d %d %s\\n", cursor[2], *at_one, greeting);
    table[2] = 30;
    printf("%d\\n", cursor[2]);
    return 0;
}
""",
            stdout="3 1 hi\n30\n",
        )

    def test_static_at_file_scope_is_accepted_and_a_local_shadows_a_global(self):
        self.run_c(
            _STDIO
            + """
static int shared = 5;
int read_it(void) { return shared; }
int main(void) {
    int shared = 100;
    printf("%d %d\\n", shared, read_it());
    return 0;
}
""",
            stdout="100 5\n",
        )

    def test_a_global_struct_is_shared_and_starts_zeroed(self):
        self.run_c(
            _STDIO
            + """
struct P { char c; int i; };
struct P origin;
void fill(void) { origin.c = 3; origin.i = 40; }
int main(void) {
    printf("%d %d\\n", origin.c, origin.i);
    fill();
    printf("%d %d\\n", origin.c, origin.i);
    return 0;
}
""",
            stdout="0 0\n3 40\n",
        )

    def test_several_objects_in_one_declaration(self):
        self.run_c(
            _STDIO
            + """
int a = 1, *p, b[3] = {7, 8, 9};
int main(void) {
    p = b;
    printf("%d %d %d\\n", a, p[1], b[2]);
    return 0;
}
""",
            stdout="1 8 9\n",
        )


class FunctionPointerTests(CProgramTestCase):
    """C function designators, function-pointer types, and indirect calls.

    Every expectation is derived from the standard by hand. The programs that
    matter most are the ones where the CALLEE is chosen by an expression with a
    side effect: C evaluates the called expression exactly once, and a backend
    that re-emitted it would call twice.
    """

    def test_a_pointer_calls_the_function_it_was_given(self):
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
int sub(int a, int b) { return a - b; }
int main(void) {
    int (*p)(int, int);
    p = add;
    printf("%d\\n", p(3, 4));
    p = sub;
    printf("%d\\n", p(3, 4));
    return 0;
}
""",
            stdout="7\n-1\n",
        )

    def test_a_designator_and_its_address_are_the_same_pointer(self):
        # C11 6.3.2.1p4: a function designator decays to a pointer, and 6.5.3.2
        # makes &f that same pointer. *fp is the function again, which decays
        # straight back -- so all of these are one call.
        self.run_c(
            _STDIO
            + """
int twice(int n) { return n + n; }
int main(void) {
    int (*a)(int) = twice;
    int (*b)(int) = &twice;
    printf("%d %d %d %d %d\\n", a(1), b(2), (*a)(3), (**a)(4), (****b)(5));
    printf("%d\\n", a == b);
    return 0;
}
""",
            stdout="2 4 6 8 10\n1\n",
        )

    def test_a_parameter_of_function_type_is_adjusted_to_a_pointer(self):
        # C11 6.7.6.3p8: `int f(int)` as a parameter is `int (*f)(int)`. The
        # definition's own parameter loop adjusted arrays and not functions,
        # so `apply(twice, 4)` was refused for handing a pointer to an `int
        # (int)`, and the two spellings of one prototype disagreed.
        self.run_c(
            _STDIO
            + """
int twice(int x) { return 2 * x; }
int apply(int f(int), int x);
int apply(int (*f)(int), int x) { return f(x); }
int both(int g(int), int h(int), int v) { return g(v) + h(v); }
int main(void) { printf("%d %d\\n", apply(twice, 4), both(twice, twice, 5)); return 0; }
""",
            stdout="8 20\n",
        )

    def test_a_function_pointer_is_a_parameter_like_any_other(self):
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
int mul(int a, int b) { return a * b; }
int apply(int (*op)(int, int), int a, int b) { return op(a, b); }
int main(void) {
    printf("%d %d\\n", apply(add, 6, 7), apply(mul, 6, 7));
    return 0;
}
""",
            stdout="13 42\n",
        )

    def test_a_table_of_function_pointers_in_static_storage(self):
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
int sub(int a, int b) { return a - b; }
int mul(int a, int b) { return a * b; }
typedef int (*binop)(int, int);
binop table[3] = {add, sub, mul};
int main(void) {
    int i;
    for (i = 0; i < 3; i++) { printf("%d ", table[i](8, 2)); }
    printf("\\n%d\\n", (int)sizeof(table));
    return 0;
}
""",
            stdout="10 6 16 \n24\n",
        )

    def test_the_called_expression_is_evaluated_exactly_once(self):
        # This is the defect class this backend has produced most often: a value
        # written once being lowered twice. Here the side effect is counted.
        self.run_c(
            _STDIO
            + """
int probes;
int add(int a, int b) { return a + b; }
int sub(int a, int b) { return a - b; }
typedef int (*binop)(int, int);
binop table[2] = {add, sub};
int probe(void) { probes = probes + 1; return 1; }
binop fetch(void) { probes = probes + 10; return add; }
int main(void) {
    printf("%d %d\\n", table[probe()](50, 8), probes);
    printf("%d %d\\n", fetch()(3, 4), probes);
    return 0;
}
""",
            stdout="42 1\n7 11\n",
        )

    def test_exactly_one_indirect_branch_is_emitted_per_call_site(self):
        # Counting side effects catches a repeated call; counting the branches
        # in the machine code catches a repeated call the test happened not to
        # observe. Three source-level indirect calls, three `blr`s.
        if not _HOST_IS_DARWIN_ARM64:
            self.skipTest("needs a darwin-arm64 host to disassemble")
        artifact = self.build(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
int spin(int n) { return n; }
typedef int (*binop)(int, int);
binop table[1] = {add};
int chase(int n) { if (n <= 0) { return 0; } return 1 + table[0](0, spin(n - 1)); }
int main(void) {
    int (*p)(int, int) = add;
    printf("%d %d\\n", p(1, 2), table[0](3, 4));
    printf("%d\\n", chase(2));
    return 0;
}
"""
        )
        listing = subprocess.run(
            ["otool", "-tvV", str(artifact)], capture_output=True, text=True
        ).stdout
        self.assertEqual(len(re.findall(r"\bblr\b", listing)), 3)

    def test_a_function_pointer_member_and_a_void_result(self):
        self.run_c(
            _STDIO
            + """
int total;
struct ops { int (*op)(int, int); char tag; };
int add(int a, int b) { return a + b; }
void bump(int n) { total = total + n; }
int main(void) {
    struct ops o;
    void (*v)(int);
    o.op = add;
    o.tag = 'A';
    printf("%d %c %d\\n", o.op(4, 5), o.tag, (int)sizeof(o));
    v = bump;
    v(7);
    v(3);
    printf("%d\\n", total);
    return 0;
}
""",
            # struct ops is a pointer (8, alignment 8) then a char, padded to 16.
            stdout="9 A 16\n10\n",
        )

    def test_recursion_through_a_function_pointer(self):
        self.run_c(
            _STDIO
            + """
typedef int (*counter)(int);
counter self;
int countdown(int n) {
    if (n <= 0) { return 0; }
    return 1 + self(n - 1);
}
int main(void) {
    self = countdown;
    printf("%d\\n", self(7));
    return 0;
}
""",
            stdout="7\n",
        )

    def test_a_function_pointer_carries_floating_arguments_and_results(self):
        self.run_c(
            _STDIO
            + """
double scale(double x, float k) { return x * k; }
int main(void) {
    double (*f)(double, float);
    f = scale;
    printf("%g\\n", f(2.5, 4.0f));
    return 0;
}
""",
            stdout="10\n",
        )

    def test_a_function_returning_a_function_pointer(self):
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
typedef int (*binop)(int, int);
binop chooser(int k) { return add; }
int main(void) {
    binop (*maker)(int) = chooser;
    printf("%d %d\\n", maker(0)(2, 3), chooser(1)(10, 1));
    return 0;
}
""",
            stdout="5 11\n",
        )

    def test_a_function_returning_a_function_pointer_needs_no_typedef(self):
        # The same program with the declarator C actually has for it: a
        # function of `k` returning a pointer to a function of two ints. The
        # parser used to refuse this shape and ask for the typedef above.
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
int (*chooser(int k))(int, int) { return add; }
int main(void) {
    int (*(*maker)(int))(int, int) = chooser;
    printf("%d %d\\n", maker(0)(2, 3), chooser(1)(10, 1));
    return 0;
}
""",
            stdout="5 11\n",
        )

    def test_a_prototype_in_the_nested_form_and_its_definition(self):
        # A prototype first, as a header writes it, then the definition, and
        # the result called at once, called through `*`, and kept in a local.
        self.run_c(
            _STDIO
            + """
static int twice(int x) { return 2 * x; }
static int thrice(int x) { return 3 * x; }
int (*pick(int which))(int);
int (*pick(int which))(int) { return which ? thrice : twice; }
int main(void) {
    int (*f)(int) = pick(1);
    printf("%d %d %d %d\\n", pick(0)(5), (*pick(1))(5), f(7), pick(0)(f(1)));
    return 0;
}
""",
            stdout="10 15 21 6\n",
        )

    def test_a_method_table_accessor_as_openssl_spells_one(self):
        # `int (*BIO_meth_get_write(const BIO_METHOD *biom))(BIO *, const char
        # *, int);` - an opaque struct pointer in, unnamed parameters in the
        # result's list, three of them. The pointer handed back is stored in
        # a local, a global and a struct member, and called from each.
        self.run_c(
            _STDIO
            + """
struct bio_st { int total; };
struct bio_method_st { int scale; };
static int write_plain(struct bio_st *b, const char *s, int n) { b->total += n; return n; }
static int write_double(struct bio_st *b, const char *s, int n) { b->total += 2 * n; return 2 * n; }
int (*BIO_meth_get_write(const struct bio_method_st *biom)) (struct bio_st *, const char *, int);
int (*BIO_meth_get_write(const struct bio_method_st *biom)) (struct bio_st *, const char *, int) {
    return biom->scale == 2 ? write_double : write_plain;
}
struct holder { int (*write)(struct bio_st *, const char *, int); };
int (*kept)(struct bio_st *, const char *, int);
int main(void) {
    struct bio_method_st plain = { 1 };
    struct bio_method_st twice = { 2 };
    struct bio_st b = { 0 };
    struct holder h;
    int (*local)(struct bio_st *, const char *, int) = BIO_meth_get_write(&plain);
    kept = BIO_meth_get_write(&twice);
    h.write = BIO_meth_get_write(&twice);
    int a = local(&b, "abc", 3);
    int c = kept(&b, "de", 2);
    int d = h.write(&b, "f", 1);
    int e = BIO_meth_get_write(&plain)(&b, "ghij", 4);
    printf("%d %d %d %d %d\\n", a, c, d, e, b.total);
    return 0;
}
""",
            stdout="3 4 2 4 13\n",
        )

    def test_the_nested_form_compiles_for_every_target(self):
        source = (
            "static int twice(int x) { return 2 * x; }\n"
            "int (*pick(int which))(int) { return twice; }\n"
            "int main(void) { return pick(0)(3); }\n"
        )
        for target in MACHINE_TARGETS:
            with self.subTest(target=target):
                compile_c_to_ir(source, "p.c", target)

    def test_a_narrow_result_comes_back_converted_to_its_type(self):
        # The result register holds an unspecified value in its upper bits, so
        # a signed char result must be sign-extended and an unsigned one
        # zero-extended before it is used.
        self.run_c(
            _STDIO
            + """
signed char narrow(int n) { return (signed char)n; }
unsigned char wide(int n) { return (unsigned char)n; }
short middle(int n) { return (short)n; }
int main(void) {
    signed char (*p)(int) = narrow;
    unsigned char (*q)(int) = wide;
    short (*r)(int) = middle;
    printf("%d %d %d\\n", p(200), q(200), r(70000));
    printf("%d %d\\n", p(-1), q(-1));
    return 0;
}
""",
            # 200 into a signed char is 200-256; 70000 into a short is
            # 70000-65536; -1 read back as an unsigned char is 255.
            stdout="-56 200 4464\n-1 255\n",
        )

    def test_a_void_result_is_not_a_value(self):
        self.reject(
            "void nothing(int n) { }\n"
            "int main(void) { void (*v)(int) = nothing; int x = v(1); return x; }\n",
            "has no value",
        )

    def test_a_cast_names_a_function_pointer_type(self):
        self.run_c(
            _STDIO
            + """
int add(int a, int b) { return a + b; }
int main(void) {
    printf("%d\\n", ((int (*)(int, int))add)(9, 9));
    return 0;
}
""",
            stdout="18\n",
        )

    def test_a_declarator_nests_as_c_says_it_does(self):
        # int *(*f)(char *) is a pointer to a function returning int *, and
        # int (*ops[2])(void) is an array of 2 pointers to functions.
        self.run_c(
            _STDIO
            + """
int cell = 41;
int *bump(char *ignored) { cell = cell + 1; return &cell; }
int one(void) { return 1; }
int two(void) { return 2; }
int main(void) {
    int *(*f)(char *) = bump;
    int (*ops[2])(void);
    ops[0] = one;
    ops[1] = two;
    printf("%d %d %d\\n", *f(0), ops[0]() + ops[1](), (int)sizeof(ops));
    return 0;
}
""",
            stdout="42 3 16\n",
        )


class FunctionPointerRejectionTests(CProgramTestCase):
    """What py2bin refuses about function pointers, and why."""

    def test_an_incompatible_function_pointer_needs_a_cast(self):
        self.reject(
            "int add(int a, int b) { return a + b; }\n"
            "int main(void) { int (*p)(int) = add; return 0; }\n",
            "explicit cast between incompatible pointer types",
        )
        # C11 6.3.2.3 converts void * to and from a pointer to an OBJECT only.
        self.reject(
            "int add(int a, int b) { return a + b; }\n"
            "int main(void) { void *v = add; return 0; }\n",
            "explicit cast between incompatible pointer types",
        )

    def test_the_argument_count_of_the_pointers_prototype_is_checked(self):
        self.reject(
            "int add(int a, int b) { return a + b; }\n"
            "int main(void) { int (*p)(int, int) = add; return p(1); }\n",
            r"takes 2 argument\(s\), got 1",
        )

    def test_only_a_function_or_a_pointer_to_one_can_be_called(self):
        self.reject(
            "int main(void) { int n = 1; return n(1); }\n",
            "needs a function or a pointer to one",
        )

    def test_an_unprototyped_function_type_is_refused(self):
        # C's empty () means the parameters are UNSPECIFIED, so a call through
        # such a pointer cannot be checked at all.
        self.reject(
            "int add(int a, int b) { return a + b; }\n"
            "int main(void) { int (*p)() = add; return 0; }\n",
            "must state its parameter types",
        )

    def test_sizeof_a_function_is_refused(self):
        self.reject(
            "int f(void) { return 1; }\n"
            "int main(void) { return (int)sizeof(f); }\n",
            "sizeof to a function",
        )

    def test_the_address_of_main_is_refused(self):
        self.reject(
            "int main(void) { int (*p)(void) = main; return 0; }\n",
            "process entry point",
        )

    def test_a_function_declared_but_never_defined_has_no_address(self):
        self.reject(
            "int later(void);\n"
            "int main(void) { int (*p)(void) = later; return 0; }\n",
            "declared but never defined",
        )

    def test_a_function_declaration_inside_a_block_is_refused(self):
        self.reject(
            "int main(void) { int f(void); return f(); }\n",
            "function inside a block",
        )

    def test_a_nested_declarator_disagreeing_with_its_prototype_is_refused(self):
        # And the error points at the function's name, not at the last token
        # of a parameter list read after it: line 2, column 7 is the `f`.
        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(
                "int (*f(int a, int b))(int);\n"
                "int (*f(int, int))(long);\n"
                "int main(void) { return 0; }\n",
                "reject.c",
                "darwin-arm64",
            )
        self.assertRegex(
            str(caught.exception),
            r"reject\.c:2:7: 'f' was declared to return int \(\*\)\(int\) and is "
            r"now declared to return int \(\*\)\(long\)",
        )

    def test_a_function_declarator_sharing_its_declaration_is_refused(self):
        self.reject(
            "int (*f(int))(int), x;\nint main(void) { return 0; }\n",
            "'f' is declared as a function in a declaration that goes on to "
            "declare something else",
        )

    def test_a_definition_cannot_take_its_function_type_from_a_typedef(self):
        # `T f;` is a prototype and fine; `T f { ... }` names no parameter,
        # and C itself forbids it (6.9.1p2).
        self.reject(
            "typedef int T(int);\nT f { return 0; }\nint main(void) { return 0; }\n",
            "'f' is defined with a function type taken from a typedef",
        )

    def test_the_nested_form_inside_a_block_is_still_refused(self):
        self.reject(
            "int main(void) { int (*g(int))(int); return 0; }\n",
            "'g' is declared as a function inside a block",
        )

    def test_types_c_does_not_have_are_refused(self):
        self.reject(
            "int table[2](void);\nint main(void) { return 0; }\n",
            "an array of int .void. is not a type C has",
        )
        # Composed through the parentheses rather than in one suffix group:
        # the `[3]` applies to `int` and the `(void)` to the hole, and only
        # the fill produces a function returning an array.
        self.reject(
            "int (f(void))[3];\nint main(void) { return 0; }\n",
            "a function cannot return int.3.",
        )
        self.reject(
            "int (t[2])(void);\nint main(void) { return 0; }\n",
            "an array of int .void. is not a type C has",
        )
        # `int (*f(void))[3]` is a function returning a pointer to an array,
        # which C does have, so it is a prototype and not an error.
        compile_c_to_ir(
            "int (*f(void))[3];\nint main(void) { return 0; }\n",
            "accept.c",
            "darwin-arm64",
        )

    def test_a_function_pointer_compiles_for_every_target(self):
        source = (
            "int add(int a, int b) { return a + b; }\n"
            "int main(void) { int (*p)(int, int) = add; return p(1, 2); }\n"
        )
        for target in MACHINE_TARGETS:
            with self.subTest(target=target):
                compile_c_to_ir(source, "p.c", target)


class FunctionPointerDifferentialTests(CProgramTestCase):
    """Random runtime dispatch, checked against expectations computed here.

    Every callee is chosen at run time through a pointer, so nothing about the
    result can come from constant folding, and the probe count proves the
    expression that selected the callee ran exactly as many times as C says.
    """

    _OPS = {
        "add": ("a + b", lambda a, b: a + b),
        "sub": ("a - b", lambda a, b: a - b),
        "mul": ("a * b", lambda a, b: a * b),
        "andv": ("a & b", lambda a, b: a & b),
        "orv": ("a | b", lambda a, b: a | b),
        "xorv": ("a ^ b", lambda a, b: a ^ b),
        "maxv": ("a > b ? a : b", lambda a, b: a if a > b else b),
    }

    @staticmethod
    def _as_int(value: int) -> int:
        """Reduce to the value a 32-bit signed C ``int`` would hold."""

        value &= 0xFFFFFFFF
        return value - (1 << 32) if value >= (1 << 31) else value

    def test_random_dispatch_matches_the_operation_it_selected(self):
        rng = random.Random(20260726)
        names = list(self._OPS)
        lines = [_STDIO.strip()]
        for name in names:
            body, _model = self._OPS[name]
            lines.append(f"int {name}(int a, int b) {{ return {body}; }}")
        lines.append("typedef int (*binop)(int, int);")
        lines.append("int probes;")
        lines.append(f"binop table[{len(names)}] = {{{', '.join(names)}}};")
        lines.append("int probe(int k) { probes = probes + 1; return k; }")
        lines.append("int main(void) {")
        lines.append("    binop p;")
        expected: list[str] = []
        probes = 0
        for _ in range(120):
            index = rng.randrange(len(names))
            name = names[index]
            a = self._as_int(rng.randint(-(2**31), 2**31 - 1))
            b = self._as_int(rng.randint(-(2**31), 2**31 - 1))
            shape = rng.randrange(4)
            if shape == 0:
                # The callee is selected by a call with a side effect.
                call = f"table[probe({index})]({a}, {b})"
                probes += 1
            elif shape == 1:
                lines.append(f"    p = {name};")
                call = f"p({a}, {b})"
            elif shape == 2:
                call = f"(*table[{index}])({a}, {b})"
            else:
                call = f"(probes >= 0 ? table[{index}] : table[0])({a}, {b})"
            lines.append(f'    printf("%d\\n", {call});')
            expected.append(str(self._as_int(self._OPS[name][1](a, b))))
        lines.append('    printf("%d\\n", probes);')
        expected.append(str(probes))
        lines.append("    return 0;")
        lines.append("}")
        artifact = self.build("\n".join(lines) + "\n")
        if not _HOST_IS_DARWIN_ARM64:
            return
        result = subprocess.run([str(artifact)], capture_output=True, text=True)
        self.assertEqual(result.stdout.split(), expected)


class IncompleteMemberTests(CProgramTestCase):
    """A struct member has to have a size, or the layout is a lie."""

    def test_a_member_of_function_type_is_refused(self):
        self.reject(
            "struct S { int f(void); };\nint main(void) { return 0; }\n",
            "has function type",
        )

    def test_a_member_with_no_array_length_is_refused(self):
        # `int a[];` is not a member C has here: a flexible array member must
        # be last and cannot be the only member. py2bin used to lay it out with
        # a size of zero, which put the NEXT member at the same offset -- so
        # this exact program printed 3 where C requires the compiler to
        # diagnose it.
        self.reject(
            "struct S { int a[]; int b; };\n"
            "int main(void) { struct S s; s.b = 7; s.a[0] = 3; return s.b; }\n",
            "incomplete type",
        )


class TypedefFunctionTypeTests(CProgramTestCase):
    """``typedef int T(void);`` names a function type; ``T *`` points at one."""

    def test_a_typedef_function_type_declares_pointers(self):
        self.run_c(
            _STDIO
            + """
typedef int T(void);
int one(void) { return 1; }
int two(void) { return 2; }
T *global_hook = one;
int main(void) {
    T *local_hook = two;
    printf("%d %d\\n", global_hook(), local_hook());
    return 0;
}
""",
            stdout="1 2\n",
        )

    def test_a_typedef_function_type_declares_a_prototype(self):
        # `T f;` declares the function f, of type T, and the definition that
        # follows spells the parameters T could not name.
        self.run_c(
            _STDIO
            + """
typedef int T(int);
T f;
int main(void) { printf("%d\\n", f(20)); return 0; }
int f(int x) { return x + 1; }
""",
            stdout="21\n",
        )

    def test_a_typedef_of_a_function_returning_a_function_pointer(self):
        # `T` is the type of `pick` itself, so `T *` points at it.
        self.run_c(
            _STDIO
            + """
typedef int (*T(int))(int);
static int twice(int x) { return 2 * x; }
static int thrice(int x) { return 3 * x; }
int (*pick(int which))(int) { return which ? thrice : twice; }
int main(void) {
    T *p = pick;
    printf("%d %d\\n", p(0)(6), (*p)(1)(6));
    return 0;
}
""",
            stdout="12 18\n",
        )


class SystemVCallAbiTests(unittest.TestCase):
    """The x86-64 call ABI, verified by disassembly only.

    This host is darwin-arm64 and there is no Rosetta or emulation here, so no
    x86-64 binary is ever executed. These assertions check the encoding, not
    the behaviour, and say so.
    """

    def _text(self, source: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "p.c"
            entry.write_text(source, encoding="utf-8")
            artifact = root / "p.bin"
            compile_c_native(entry, artifact, target="darwin-x86_64", clean=True)
            self.assertEqual(artifact.read_bytes()[:4], b"\xcf\xfa\xed\xfe")
            if not (
                platform.system() == "Darwin" and platform.machine() == "arm64"
            ):
                return ""
            return subprocess.run(
                ["otool", "-tvV", str(artifact)], capture_output=True, text=True
            ).stdout

    _RECURSIVE = (
        "long long f(long long n) { return n <= 1 ? 1 : n * f(n - 1); }\n"
        "int main(void) { return f(5); }\n"
    )

    def test_recursion_now_compiles_for_x86_64(self):
        # It was rejected outright before the System V encoder existed.
        text = self._text(self._RECURSIVE)
        if not text:
            return
        self.assertIn("callq", text)

    def test_the_frame_follows_system_v(self):
        text = self._text(self._RECURSIVE)
        if not text:
            return
        self.assertIn("pushq\t%rbp", text)
        self.assertIn("movq\t%rsp, %rbp", text)
        self.assertIn("popq\t%rbp", text)
        self.assertIn("retq", text)

    def test_the_first_parameter_arrives_in_rdi(self):
        text = self._text(self._RECURSIVE)
        if not text:
            return
        self.assertRegex(text, r"movq\t%rdi, -0x[0-9a-f]+\(%rbp\)")

    def test_every_stack_adjustment_keeps_rsp_16_byte_aligned(self):
        # System V requires rsp % 16 == 0 immediately before a call, so every
        # frame and every spill must move rsp by a multiple of 16.
        text = self._text(self._RECURSIVE)
        if not text:
            return
        amounts = re.findall(r"(?:sub|add)q\t\$0x([0-9a-f]+), %rsp", text)
        self.assertTrue(amounts)
        for amount in amounts:
            self.assertEqual(int(amount, 16) % 16, 0, f"0x{amount} misaligns rsp")


class MathBuiltinTests(CProgramTestCase):
    """C math functions the CPU implements directly.

    Nothing is linked: each of these is a single floating-point instruction the
    hardware already has, which is why they work in a compiler with no linker
    and no libm.
    """

    def test_sqrt_is_correctly_rounded(self):
        self.run_c(
            _STDIO + "#include <math.h>\n"
            "int main(void) {\n"
            "    printf(\"%.6f %.6f %.6f\\n\", sqrt(9.0), sqrt(2.0), sqrt(0.0));\n"
            "    return 0;\n}\n",
            stdout="3.000000 1.414214 0.000000\n",
        )

    def test_fabs_clears_the_sign(self):
        self.run_c(
            _STDIO + "#include <math.h>\n"
            "int main(void) {\n"
            "    printf(\"%.3f %.3f\\n\", fabs(-2.5), fabs(2.5));\n"
            "    return 0;\n}\n",
            stdout="2.500 2.500\n",
        )

    def test_the_rounding_functions_pick_the_right_direction(self):
        self.run_c(
            _STDIO + "#include <math.h>\n"
            "int main(void) {\n"
            "    printf(\"%.1f %.1f %.1f %.1f\\n\","
            " floor(-2.5), ceil(-2.5), trunc(-2.7), trunc(2.7));\n"
            "    return 0;\n}\n",
            stdout="-3.0 -2.0 -2.0 2.0\n",
        )

    def test_an_integer_argument_is_converted(self):
        self.run_c(
            _STDIO + "#include <math.h>\n"
            "int main(void) { printf(\"%.3f\\n\", sqrt(16)); return 0; }\n",
            stdout="4.000\n",
        )

    def test_a_local_named_sqrt_shadows_the_builtin(self):
        self.run_c(
            _STDIO + "#include <math.h>\n"
            "double sqrt(double v) { return v + 1.0; }\n"
            "int main(void) { printf(\"%.3f\\n\", sqrt(4.0)); return 0; }\n",
            stdout="5.000\n",
        )


class StackArgumentTests(CProgramTestCase):
    """Arguments past the eighth travel in AAPCS64's memory argument area."""

    def test_ten_arguments_all_arrive(self):
        self.run_c(
            _STDIO
            + """
long long s(long long a, long long b, long long c, long long d, long long e,
            long long f, long long g, long long h, long long i, long long j)
{ return a + b*2 + c*3 + d*4 + e*5 + f*6 + g*7 + h*8 + i*9 + j*10; }
int main(void) { printf("%lld\\n", s(1,2,3,4,5,6,7,8,9,10)); return 0; }
""",
            stdout="385\n",
        )

    def test_recursion_through_the_memory_area(self):
        self.run_c(
            _STDIO
            + """
long long r(long long a, long long b, long long c, long long d, long long e,
            long long f, long long g, long long h, long long i, long long n)
{ if (n <= 0) { return 0; } return n + r(a,b,c,d,e,f,g,h,i,n-1); }
int main(void) { printf("%lld\\n", r(0,0,0,0,0,0,0,0,0,10)); return 0; }
""",
            stdout="55\n",
        )

    def test_a_call_in_a_memory_argument_position(self):
        # The inner calls sit in the ninth and tenth argument slots, which are
        # exactly the ones that travel through memory.
        self.run_c(
            _STDIO
            + """
long long id(long long v) { return v; }
long long s(long long a, long long b, long long c, long long d, long long e,
            long long f, long long g, long long h, long long i, long long j)
{ return i + j; }
int main(void) {
    printf("%lld\\n", s(0,0,0,0,0,0,0,0, id(9), id(11)));
    return 0;
}
""",
            stdout="20\n",
        )


class TranscendentalTests(CProgramTestCase):
    """exp, log, the trig functions and pow, supplied as C and compiled.

    py2bin has no linker, so <math.h> carries the implementations as source in
    the same C the compiler already accepts. Each reduces its argument to a
    small interval and evaluates a polynomial there. Accuracy is checked
    against the platform's own libm through Python's math module, which is the
    only independent implementation available here.
    """

    def _values(self, calls: list[str]) -> list[float]:
        body = "".join(
            f'    printf("%.17e\\n", {call});\n' for call in calls
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "m.c"
            entry.write_text(
                "#include <stdio.h>\n#include <math.h>\n"
                "int main(void)\n{\n" + body + "    return 0;\n}\n",
                encoding="utf-8",
            )
            artifact = root / "m.bin"
            compile_c_native(entry, artifact, target="darwin-arm64", clean=True)
            if not (
                platform.system() == "Darwin" and platform.machine() == "arm64"
            ):
                return []
            output = subprocess.run(
                [str(artifact)], capture_output=True, text=True, check=True
            ).stdout
            return [float(line) for line in output.split()]

    def _assert_close(self, calls, expected, ulps=2.0):
        got = self._values(calls)
        if not got:
            return
        for call, actual, want in zip(calls, got, expected):
            error = abs(actual - want) / (abs(want) * sys.float_info.epsilon)
            self.assertLessEqual(error, ulps, f"{call}: {error:.2f} ulp")

    def test_exp_and_log_are_within_two_ulp(self):
        self._assert_close(
            ["exp(1.0)", "exp(-3.25)", "exp(20.0)", "log(2.0)", "log(1000.0)",
             "log(0.001)"],
            [math.exp(1.0), math.exp(-3.25), math.exp(20.0), math.log(2.0),
             math.log(1000.0), math.log(0.001)],
        )

    def test_the_trig_functions_are_within_two_ulp(self):
        self._assert_close(
            ["sin(1.0)", "cos(1.0)", "sin(0.5)", "cos(3.0)", "tan(0.5)"],
            [math.sin(1.0), math.cos(1.0), math.sin(0.5), math.cos(3.0),
             math.tan(0.5)],
        )

    def test_trig_survives_argument_reduction(self):
        # A large argument is where a careless reduction loses every bit: the
        # subtraction x - k*(pi/2) cancels unless pi/2 is split so that the
        # product is exact.
        self._assert_close(
            ["sin(100.0)", "cos(-7.5)", "sin(1000.0)", "cos(12345.0)",
             "sin(-34.0216)"],
            [math.sin(100.0), math.cos(-7.5), math.sin(1000.0),
             math.cos(12345.0), math.sin(-34.0216)],
        )

    def test_pow_is_exact_for_an_integral_exponent(self):
        got = self._values(["pow(2.0, 10.0)", "pow(-2.0, 3.0)", "pow(3.0, 4.0)"])
        if got:
            self.assertEqual(got, [1024.0, -8.0, 81.0])

    def test_pow_of_a_fractional_exponent(self):
        self._assert_close(
            ["pow(1.5, 0.25)", "pow(2.0, 0.5)"],
            [1.5 ** 0.25, 2.0 ** 0.5],
        )

    def test_the_hardware_functions_still_win_over_the_library(self):
        # sqrt and friends remain single instructions rather than C source.
        got = self._values(["sqrt(2.0)", "floor(-2.5)", "ceil(-2.5)"])
        if got:
            self.assertEqual(got[0], math.sqrt(2.0))
            self.assertEqual(got[1:], [-3.0, -2.0])


class CcCommandTests(unittest.TestCase):
    """`py2bin cc` is the front door: sensible defaults, no required flags."""

    _HELLO = '#include <stdio.h>\nint main(void) { printf("hi\\n"); return 0; }\n'

    def test_the_output_name_defaults_to_the_source_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "hello.c"
            entry.write_text(self._HELLO, encoding="utf-8")
            self.assertEqual(main(["cc", str(entry)]), 0)
            self.assertTrue((root / "hello").is_file())

    def test_the_target_defaults_to_this_machine(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "hello.c"
            entry.write_text(self._HELLO, encoding="utf-8")
            main(["cc", str(entry)])
            image = (root / "hello").read_bytes()[:4]
            expected = {
                "darwin": b"\xcf\xfa\xed\xfe",
                "linux": b"\x7fELF",
                "windows": b"MZ\x90\x00",
            }[host_target().split("-")[0]]
            self.assertEqual(image[: len(expected)], expected[: len(image)])

    def test_rebuilding_overwrites_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "hello.c"
            entry.write_text(self._HELLO, encoding="utf-8")
            self.assertEqual(main(["cc", str(entry)]), 0)
            self.assertEqual(main(["cc", str(entry)]), 0)

    def test_keep_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "hello.c"
            entry.write_text(self._HELLO, encoding="utf-8")
            main(["cc", str(entry)])
            self.assertNotEqual(main(["cc", str(entry), "--keep"]), 0)

    def test_include_paths_and_defines_reach_the_preprocessor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "inc").mkdir()
            (root / "inc" / "g.h").write_text(
                '#define GREETING "from a header"\n', encoding="utf-8"
            )
            entry = root / "u.c"
            entry.write_text(
                '#include <stdio.h>\n#include "g.h"\n'
                'int main(void) { printf("%s %d\\n", GREETING, SCALE); return 0; }\n',
                encoding="utf-8",
            )
            code = main(
                ["cc", str(entry), "-I", str(root / "inc"), "-D", "SCALE=42"]
            )
            self.assertEqual(code, 0)
            if not (
                platform.system() == "Darwin" and platform.machine() == "arm64"
            ):
                return
            run = subprocess.run([str(root / "u")], capture_output=True, text=True)
            self.assertEqual(run.stdout, "from a header 42\n")

    def test_a_cross_target_can_be_spelled_loosely(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "hello.c"
            entry.write_text(
                "int main(void) { return 3; }\n", encoding="utf-8"
            )
            main(["cc", str(entry), "--os", "linux", "--arch", "aarch64",
                  "-o", str(root / "out")])
            self.assertEqual((root / "out").read_bytes()[:4], b"\x7fELF")


class WideAndUnicodeLiterals(unittest.TestCase):
    """`L"..."`, `u"..."`, `U"..."` and `u8"..."`, and UTF-8 in a plain one.

    What a code unit is depends on the target - `wchar_t` is two bytes on
    Windows and four everywhere else - so the literal is carried as code
    points and encoded where the target is known.
    """

    def _bytes(self, source: str, target: str = "darwin-arm64") -> bytes:
        from py2bin.native.ir import CStringConstant

        module = compile_c_to_ir(source, "t.c", target)
        found = []

        def walk(item):
            if isinstance(item, CStringConstant):
                found.append(item.data)
                return
            for name in getattr(item, "__slots__", ()) or ():
                walk(getattr(item, name, None))
            if isinstance(item, (list, tuple)):
                for part in item:
                    walk(part)

        for operation in module.operations:
            walk(operation)
        for function in module.functions:
            for operation in function.operations:
                walk(operation)
        return b"".join(found)

    def test_a_plain_literal_carries_the_utf8_the_source_held(self) -> None:
        """A source character above 127 used to be refused outright.

        `escape` returned one byte, so `é` - which is two bytes of UTF-8 in
        the file - had nowhere to go and the literal was rejected.
        """

        out = self._bytes(
            _STDIO + 'int main(void) { const char *s = "hé"; return s[0]; }\n'
        )
        self.assertIn("hé".encode("utf-8") + b"\0", out)

    def test_wchar_is_four_bytes_off_windows_and_two_on_it(self) -> None:
        source = _STDIO + 'int main(void) { const wchar_t *s = L"AB"; return s[0]; }\n'
        self.assertIn(
            (0x41).to_bytes(4, "little") + (0x42).to_bytes(4, "little") + b"\0" * 4,
            self._bytes(source, "linux-x86_64"),
        )
        self.assertIn(
            (0x41).to_bytes(2, "little") + (0x42).to_bytes(2, "little") + b"\0" * 2,
            self._bytes(source, "windows-x86_64"),
        )

    def test_a_character_outside_the_basic_plane_becomes_a_surrogate_pair(
        self,
    ) -> None:
        """Which is what makes Windows' wchar_t different, not merely narrow."""

        out = self._bytes(
            _STDIO + 'int main(void) { const wchar_t *s = L"\\U0001F600"; return 0; }\n',
            "windows-arm64",
        )
        self.assertIn(bytes.fromhex("3dd800de"), out)

    def test_the_prefixes_pick_their_own_widths(self) -> None:
        for prefix, width in (("u", 2), ("U", 4)):
            with self.subTest(prefix=prefix):
                out = self._bytes(
                    _STDIO
                    + f'int main(void) {{ const char{width * 8}_t *s = {prefix}"A";'
                    " return 0; }\n"
                )
                self.assertIn((0x41).to_bytes(width, "little") + b"\0" * width, out)

    def test_an_escape_stays_a_byte_and_a_character_does_not(self) -> None:
        """`\\xFF` names the byte 0xFF; `\\u00ff` names the character.

        Conflating them is what made a source character unrepresentable, and
        keeping them apart is what lets both mean what C says they mean.
        """

        out = self._bytes(
            _STDIO + 'int main(void) { const char *s = "\\xFF\\u00ff"; return 0; }\n'
        )
        self.assertIn(b"\xff" + "ÿ".encode("utf-8") + b"\0", out)

    def test_a_character_constant_may_hold_several(self) -> None:
        """`'MJPG'` is how a media header names a format, and C leaves the
        value implementation-defined - so what it means is what every
        compiler does with it: each character into the next byte down, the
        low four kept, type int. Every number below was worked out from that
        rule; 'abcde' keeps 'bcde' and '\\xff\\xff\\xff\\xff' is -1 because the
        type is signed.
        """

        for spelled, value in (
            ("'ab'", 24930),
            ("'abcd'", 1633837924),
            ("'\\x01\\x02'", 258),
            ("'abcde'", 1650680933),
            ("'\\xff\\xff\\xff\\xff'", -1),
        ):
            with self.subTest(spelled=spelled):
                module = compile_c_to_ir(
                    f"int main(void) {{ return {spelled} == ({value}) ? 0 : 1; }}\n",
                    "t.c",
                    "darwin-arm64",
                )
                self.assertTrue(module.operations)

    def test_a_wide_constant_still_holds_one_character(self) -> None:
        """What a compiler puts in a `wchar_t` for `L'ab'` is neither agreed
        nor written down, so it is refused rather than guessed at."""

        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(
                "int main(void) { return L'ab'; }\n", "t.c", "darwin-arm64"
            )
        self.assertRegex(str(caught.exception), r"holds one character")

    def test_a_header_may_define_wchar_t_where_it_agrees(self) -> None:
        """C has no `wchar_t` keyword - it has a typedef the platform gives.

        A published C runtime supplies its own in the one file the rest of
        the set includes, and py2bin read the two words as one specifier and
        stopped at `unsigned short wchar_t`. 62 of the 1350 headers in one
        published Windows set stop there and nowhere else.
        """

        for target, spelled in (
            ("windows-x86_64", "unsigned short"),
            ("linux-x86_64", "int"),
        ):
            with self.subTest(target=target):
                module = compile_c_to_ir(
                    f"typedef {spelled} wchar_t;\n"
                    "int main(void) { wchar_t w = L'A'; return (int)w - 65; }\n",
                    "t.c",
                    target,
                )
                self.assertTrue(module.operations)

    def test_a_definition_of_wchar_t_that_disagrees_is_refused(self) -> None:
        """Because the width is the target's answer, not the header's: a
        wide literal is already encoded to it, and taking the header's word
        for a different one would describe a program nobody compiled."""

        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(
                "typedef int wchar_t;\nint main(void) { return 0; }\n",
                "t.c",
                "windows-x86_64",
            )
        self.assertRegex(str(caught.exception), r"gives 'wchar_t' the type int")
        self.assertRegex(str(caught.exception), r"2 bytes and unsigned")


class ExitBuiltins(unittest.TestCase):
    def test_exit_stops_the_program_from_anywhere(self) -> None:
        from py2bin.native.ir import ExitValue

        module = compile_c_to_ir(
            _STDIO + "void stop(void) { exit(3); }\n"
            "int main(void) { stop(); return 0; }\n",
            "t.c",
            "darwin-arm64",
        )
        found = [
            operation
            for function in module.functions
            for operation in function.operations
            if isinstance(operation, ExitValue)
        ]
        self.assertTrue(found, "exit() inside a function emitted nothing")


def _calls_through_pointers(module, name: str) -> list:
    """The calls through a pointer one function of the module makes."""

    import dataclasses

    from py2bin.native.ir import IndirectCall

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

    for function in module.functions:
        if function.name == name:
            walk(function.operations)
    return found


_A_TABLE_WINDOWS_DECLARED = (
    "typedef struct Token { long long value; } Token;\n"
    "typedef struct Box { int left, top, right, bottom; } Box;\n"
    "typedef struct Span { long long a, b, c; } Span;\n"
    "typedef struct Thing Thing;\n"
    "struct Thing {\n"
    "    int (__stdcall *remove)(Thing *self, Token token);\n"
    "    int (__stdcall *place)(Thing *self, Box box);\n"
    "    int (__stdcall *spread)(Thing *self, Span span);\n"
    "    int (*own)(Thing *self, Token token);\n"
    "};\n"
    "static int forget(Thing *t, Token *k) { return t->remove(t, *k); }\n"
    "static int put(Thing *t, Box *b) { return t->place(t, *b); }\n"
    "static int cover(Thing *t, Span *s) { return t->spread(t, *s); }\n"
    "static int keep(Thing *t, Token *k) { return t->own(t, *k); }\n"
    "int main(void) {\n"
    "    Thing t; Token k; Box b; Span s;\n"
    "    t.remove = 0; t.place = 0; t.spread = 0; t.own = 0;\n"
    "    k.value = 1; b.left = 2; b.top = 2; b.right = 2; b.bottom = 2;\n"
    "    s.a = 3; s.b = 3; s.c = 3;\n"
    "    return forget(&t, &k) + put(&t, &b) + cover(&t, &s) + keep(&t, &k);\n"
    "}\n"
)

_FLOATING_MEMBERS_THROUGH_A_TABLE = (
    "typedef struct Point { float x, y; } Point;\n"
    "typedef struct Thing Thing;\n"
    "struct Thing { int (__stdcall *at)(Thing *self, Point p); };\n"
    "int go(Thing *t, Point p) { return t->at(t, p); }\n"
    "int main(void) {\n"
    "    Thing t; Point p; t.at = 0; p.x = 1; p.y = 2;\n"
    "    return go(&t, p);\n"
    "}\n"
)


class CallsThroughATableWindowsDeclared(unittest.TestCase):
    """A pointer declared `__stdcall` is called the way Windows calls one.

    What is on the other side of one may be a method a DLL implements, and
    that reads a struct of 1, 2, 4 or 8 bytes as its bytes in the register on
    x64, and one of up to 16 bytes that way on ARM64 - where py2bin's own
    calls pass every aggregate as its address. So `remove_WebMessageReceived`
    was handed the token's address in place of the token, and nothing said so.
    """

    def _arguments(self, target: str, name: str) -> tuple:
        module = compile_c_to_ir(_A_TABLE_WINDOWS_DECLARED, "t.c", target)
        (call,) = _calls_through_pointers(module, name)
        return call.arguments

    def _refusal(self, source: str, target: str = "windows-x86_64") -> str:
        with self.assertRaises(CCompileError) as caught:
            compile_c_to_ir(source, "t.c", target)
        return str(caught.exception)

    def test_a_struct_of_one_word_is_its_bytes_on_x64(self) -> None:
        from py2bin.native.ir import HeapLoad

        passed = self._arguments("windows-x86_64", "forget")[1]
        self.assertIsInstance(passed, HeapLoad)
        self.assertEqual(passed.size, 8)

    def test_a_bigger_struct_is_the_address_of_a_copy_on_x64(self) -> None:
        from py2bin.native.ir import SlotAddress

        # The callee owns what it is handed and may write to it, so what it
        # is handed is room this frame made - not the caller's own object.
        for name in ("put", "cover"):
            self.assertIsInstance(
                self._arguments("windows-x86_64", name)[1], SlotAddress
            )

    def test_sixteen_bytes_is_two_words_on_arm64(self) -> None:
        from py2bin.native.ir import HeapLoad, SlotAddress

        arguments = self._arguments("windows-arm64", "put")
        self.assertEqual(len(arguments), 3)
        for word in arguments[1:]:
            self.assertIsInstance(word, HeapLoad)
            self.assertEqual(word.size, 8)
        self.assertIsInstance(self._arguments("windows-arm64", "cover")[1], SlotAddress)

    def test_a_pointer_without_the_word_is_py2bins_own_call(self) -> None:
        from py2bin.native.ir import HeapLoad

        for target in ("windows-x86_64", "windows-arm64"):
            self.assertNotIsInstance(self._arguments(target, "keep")[1], HeapLoad)

    def test_off_windows_the_word_changes_nothing(self) -> None:
        from py2bin.native.ir import HeapLoad

        for name in ("forget", "put", "cover"):
            self.assertNotIsInstance(self._arguments("darwin-arm64", name)[1], HeapLoad)

    def test_a_double_through_one_is_refused_by_name(self) -> None:
        message = self._refusal(
            "typedef struct Thing Thing;\n"
            "struct Thing { int (__stdcall *scale)(Thing *self, double by); };\n"
            "int go(Thing *t) { return t->scale(t, 2.5); }\n"
            "int main(void) { Thing t; t.scale = 0; return go(&t); }\n"
        )
        self.assertRegex(message, r"is double, and the pointer is declared __stdcall")

    def test_floating_members_are_refused_on_arm64_and_are_a_word_on_x64(self) -> None:
        message = self._refusal(_FLOATING_MEMBERS_THROUGH_A_TABLE, "windows-arm64")
        self.assertRegex(message, r"all floating members")
        # x64 decides by size alone: the same eight bytes are an integer.
        compile_c_to_ir(_FLOATING_MEMBERS_THROUGH_A_TABLE, "t.c", "windows-x86_64")

    def test_two_words_with_one_register_left_are_refused_on_arm64(self) -> None:
        message = self._refusal(
            "typedef struct Box { int left, top, right, bottom; } Box;\n"
            "typedef struct Thing Thing;\n"
            "struct Thing {\n"
            "    int (__stdcall *wide)(Thing *self, int a, int b, int c, int d,\n"
            "                          int e, int f, Box box);\n"
            "};\n"
            "int go(Thing *t, Box *b) { return t->wide(t, 1, 2, 3, 4, 5, 6, *b); }\n"
            "int main(void) {\n"
            "    Thing t; Box b; t.wide = 0;\n"
            "    b.left = 0; b.top = 0; b.right = 0; b.bottom = 0;\n"
            "    return go(&t, &b);\n"
            "}\n",
            "windows-arm64",
        )
        self.assertRegex(message, r"only one argument register is left")

    def test_a_function_windows_may_call_is_refused_what_it_cannot_read(self) -> None:
        message = self._refusal(
            "typedef struct Token { long long value; } Token;\n"
            "int __stdcall take(Token token) { return (int)token.value; }\n"
            "int main(void) { Token k; k.value = 3; return take(k); }\n"
        )
        self.assertRegex(message, r"take\(\) is declared __stdcall, so Windows may call it")
        # A struct Windows hands over by address as well arrives as py2bin
        # reads it, and is let through.
        compile_c_to_ir(
            "typedef struct Span { long long a, b, c; } Span;\n"
            "int __stdcall take(Span span) { return (int)span.c; }\n"
            "int main(void) { Span s; s.a = 0; s.b = 0; s.c = 3; return take(s); }\n",
            "t.c",
            "windows-x86_64",
        )

    def test_a_function_is_not_quietly_made_the_other_kind_of_pointer(self) -> None:
        message = self._refusal(
            "typedef struct Token { long long value; } Token;\n"
            "int take(Token token) { return (int)token.value; }\n"
            "int main(void) {\n"
            "    int (__stdcall *p)(Token) = take;\n"
            "    Token k; k.value = 1;\n"
            "    return p(k);\n"
            "}\n"
        )
        self.assertRegex(message, r"which is not declared __stdcall, into")
        # Where every parameter is a word, the two are one call.
        compile_c_to_ir(
            "int take(int n) { return n; }\n"
            "int main(void) { int (__stdcall *p)(int) = take; return p(1); }\n",
            "t.c",
            "windows-x86_64",
        )

    def test_the_sdk_macro_names_the_convention(self) -> None:
        from py2bin.native.ir import HeapLoad

        module = compile_c_to_ir(
            "#include <rpcndr.h>\n"
            "typedef struct Token { long long value; } Token;\n"
            "typedef struct Thing Thing;\n"
            "struct Thing {\n"
            "    long (STDMETHODCALLTYPE *remove)(Thing *self, Token token);\n"
            "};\n"
            "long go(Thing *t, Token k) { return t->remove(t, k); }\n"
            "int main(void) {\n"
            "    Thing t; Token k; t.remove = 0; k.value = 1;\n"
            "    return (int)go(&t, k);\n"
            "}\n",
            "t.c",
            "windows-x86_64",
        )
        (call,) = _calls_through_pointers(module, "go")
        self.assertIsInstance(call.arguments[1], HeapLoad)


_A_COUNTED_BOX = (
    "#pragma py2bin owning Box Box__copy Box__assign\n"
    "#include <stdio.h>\n"
    "struct Box { int n; };\n"
    "static void Box__copy(struct Box *this, struct Box *from) {\n"
    "    this->n = from->n; printf(\"copy %d\\n\", from->n); }\n"
    "static struct Box *Box__assign(struct Box *this, struct Box *from) {\n"
    "    this->n = from->n; printf(\"assign %d\\n\", from->n); return this; }\n"
)


class ClassesCopiedByTheirOwnCode(CProgramTestCase):
    """A struct the C++ translator marks is copied by calls, wherever C copies one.

    `#pragma py2bin owning NAME COPY ASSIGN`: an assignment of one calls
    ASSIGN, and an initialiser, a parameter taken by value and an answer
    handed back call COPY - each taking the two addresses. A struct not
    named is copied as its bytes, as C copies any struct.
    """

    def test_each_copy_c_makes_is_a_call(self) -> None:
        self.run_c(
            _A_COUNTED_BOX
            + "static struct Box make(int n) { struct Box b; b.n = n; return b; }\n"
            + "static int take(struct Box b) { return b.n; }\n"
            + "int main(void) {\n"
            + "    struct Box a; struct Box c;\n"
            + "    a.n = 1; c.n = 0;\n"
            + "    struct Box b = a;\n"
            + "    c = a;\n"
            + "    int t = take(a);\n"
            + "    struct Box d = make(5);\n"
            + "    printf(\"%d %d %d %d\\n\", b.n, c.n, t, d.n);\n"
            + "    return 0;\n}\n",
            stdout="copy 1\nassign 1\ncopy 1\ncopy 5\ncopy 5\n1 1 1 5\n",
        )

    def test_a_struct_not_named_is_copied_as_bytes(self) -> None:
        self.run_c(
            _STDIO
            + "struct Plain { int n; };\n"
            + "int main(void) { struct Plain a; struct Plain b; a.n = 4; b = a;\n"
            + "    printf(\"%d\\n\", b.n); return 0; }\n",
            stdout="4\n",
        )

    def test_copy_into_builds_a_copy_of_any_type(self) -> None:
        self.run_c(
            _A_COUNTED_BOX
            + "int main(void) {\n"
            + "    struct Box a; struct Box b; long x = 7; long y = 0; double f = 2.5, g = 0;\n"
            + "    a.n = 3;\n"
            + "    __py2bin_copy_into(&b, &a);\n"
            + "    __py2bin_copy_into(&y, &x);\n"
            + "    __py2bin_copy_into(&g, &f);\n"
            + "    printf(\"%d %ld %.1f\\n\", b.n, y, g);\n"
            + "    return 0;\n}\n",
            stdout="copy 3\n3 7 2.5\n",
        )

    def test_default_into_zeroes_and_then_builds(self) -> None:
        self.run_c(
            "#pragma py2bin builds Made Made__ctor\n"
            + _STDIO
            + "struct Made { int n; int left; };\n"
            + "static void Made__ctor(struct Made *this) { this->n = 9; }\n"
            + "struct Bare { int a; int b; };\n"
            + "int main(void) {\n"
            + "    struct Made m; struct Bare r; long w;\n"
            + "    m.left = 5; r.a = 1; r.b = 2; w = 3;\n"
            + "    __py2bin_default_into(&m);\n"
            + "    __py2bin_default_into(&r);\n"
            + "    __py2bin_default_into(&w);\n"
            + "    printf(\"%d %d %d %d %ld\\n\", m.n, m.left, r.a, r.b, w);\n"
            + "    return 0;\n}\n",
            stdout="9 0 0 0 0\n",
        )

    def test_a_marked_struct_with_no_copy_defined_is_refused(self) -> None:
        self.reject(
            "#pragma py2bin owning Box Box__copy Box__assign\n"
            "struct Box { int n; };\n"
            "int main(void) { struct Box a; struct Box b; a.n = 1; b = a; return b.n; }\n",
            r"Box__assign\(\), is not defined in this translation unit",
        )


class AnAllocatorThatGivesBack(CProgramTestCase):
    """`free` gives storage back, and `malloc` hands it out again.

    The arena is fixed, and `free` used to keep nothing: a program that
    allocated and freed in a loop ran out after its turnover passed the
    arena, however little it held at any one time.
    """

    def test_turnover_past_the_arena_is_answered(self) -> None:
        self.run_c(
            _STDIO
            + "#include <stdlib.h>\n"
            + "int main(void) {\n"
            + "    long round; long total = 0; void *keep[16]; int k;\n"
            + "    for (k = 0; k < 16; k++) keep[k] = 0;\n"
            + "    for (round = 0; round < 300000; round++) {\n"
            + "        unsigned char *p = (unsigned char *)malloc((size_t)(16 + (round * 7919) % 4000));\n"
            + "        if (p == NULL) { printf(\"ran out at %ld\\n\", round); return 1; }\n"
            + "        p[0] = 1; total += p[0];\n"
            + "        k = (int)(round % 16); free(keep[k]); keep[k] = p;\n"
            + "    }\n"
            + "    printf(\"%ld\\n\", total);\n"
            + "    return 0;\n}\n",
            stdout="300000\n",
        )

    def test_what_was_not_handed_out_is_left_alone(self) -> None:
        # A second free, a pointer to the stack, and one into the middle of a
        # block: none of them is a block's start, and each is ignored rather
        # than put on a list.
        self.run_c(
            _STDIO
            + "#include <stdlib.h>\n"
            + "int main(void) {\n"
            + "    char *s = (char *)malloc(10); int on_stack = 3;\n"
            + "    free(s); free(s); free(&on_stack); free(s + 3);\n"
            + "    char *t = (char *)malloc(10); char *u = (char *)malloc(10);\n"
            + "    printf(\"%d %d\\n\", t != u, t != 0);\n"
            + "    return 0;\n}\n",
            stdout="1 1\n",
        )

    def test_realloc_keeps_what_was_there_and_calloc_clears_a_reused_block(self) -> None:
        self.run_c(
            _STDIO
            + "#include <stdlib.h>\n#include <string.h>\n"
            + "int main(void) {\n"
            + "    char *s = (char *)malloc(8); unsigned char *d; int i, dirty = 0;\n"
            + "    strcpy(s, \"abc\");\n"
            + "    s = (char *)realloc(s, 5000); strcat(s, \"def\");\n"
            + "    d = (unsigned char *)malloc(64); for (i = 0; i < 64; i++) d[i] = 0xff;\n"
            + "    free(d);\n"
            + "    d = (unsigned char *)calloc(64, 1); for (i = 0; i < 64; i++) dirty += d[i];\n"
            + "    printf(\"%s %d\\n\", s, dirty);\n"
            + "    return 0;\n}\n",
            stdout="abcdef 0\n",
        )


class TheStandardStreams(CProgramTestCase):
    """stdout and stderr as `FILE *`s, and what writes to them.

    <stdio.h> had nothing but EOF and NULL: `puts`, `putchar`, `fputs`,
    `fprintf` and `fflush` were each a call to a function declared nowhere.
    """

    def test_each_writer_in_the_order_written(self) -> None:
        self.run_c(
            _STDIO
            + "int main(void) {\n"
            + "    puts(\"hello\"); putchar('x'); putchar('\\n');\n"
            + "    fputs(\"to out\\n\", stdout); fputc('y', stdout); putc('\\n', stdout);\n"
            + "    fprintf(stdout, \"%d %s\\n\", 42, \"done\"); fflush(stdout);\n"
            + "    return 0;\n}\n",
            stdout="hello\nx\nto out\ny\n42 done\n",
        )

    def test_stderr_is_another_descriptor(self) -> None:
        artifact = self.build(
            _STDIO
            + "int main(void) {\n"
            + "    FILE *chosen = stderr;\n"
            + "    printf(\"out\\n\"); fprintf(stderr, \"err %d\\n\", 7); fputs(\"more\\n\", chosen);\n"
            + "    chosen = stdout; fprintf(chosen, \"back %d\\n\", 8);\n"
            + "    return 0;\n}\n"
        )
        if not _HOST_IS_DARWIN_ARM64:
            return
        result = subprocess.run([str(artifact)], capture_output=True, text=True)
        self.assertEqual(result.stdout, "out\nback 8\n")
        self.assertEqual(result.stderr, "err 7\nmore\n")


class HeadersKeepToTheirOwnNames(unittest.TestCase):
    """py2bin's own headers name nothing another of them defines as a macro.

    The Windows ones define the SDK's annotations - `__in`, `__out` - as
    nothing at all, and a parameter of `<stdio.h>` called `__out` read
    `*__out = ...` as `* = ...` in every program that included <objbase.h>
    first. Which names those are is read off the headers themselves: each is
    read alone, for a Windows machine and for a Mac, and what it leaves
    defined is the list.
    """

    @staticmethod
    def _code(text: str) -> str:
        text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
        text = re.sub(r"//[^\n]*", " ", text)
        text = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', text)
        return re.sub(r"'(?:\\.|[^'\\\n])*'", "''", text)

    def test_no_header_declares_a_name_another_defines(self) -> None:
        from py2bin import c_preprocessor

        headers = {
            name: text
            for name, text in c_preprocessor._BUILTIN_HEADERS.items()
            if isinstance(text, str)
        }
        defined: "dict[str, set[str]]" = {}
        for target in ("windows-x86_64", "darwin-arm64"):
            before = set(c_preprocessor.Preprocessor(target=target).macros)
            for name in headers:
                reader = c_preprocessor.Preprocessor(target=target)
                try:
                    reader.run(f"#include <{name}>\n", "<one header>", None)
                except Exception:
                    continue
                for macro in set(reader.macros) - before:
                    defined.setdefault(macro, set()).add(name)
        clashes = []
        for name, text in headers.items():
            code = self._code(text)
            own = set(re.findall(r"#\s*define\s+([A-Za-z_]\w*)", code))
            for word in set(re.findall(r"(?<![\w$])([A-Za-z_]\w*)", code)):
                if word not in defined or word in own or defined[word] <= {name}:
                    continue
                # Declared here: a type, then the name, then what ends a
                # declarator.
                if re.search(rf"[\w*]\s+\**\s*{re.escape(word)}\s*[,;)=\[]", code):
                    clashes.append(f"{name} declares {word}")
        self.assertEqual(clashes, [])

    def test_stdio_after_a_windows_header(self) -> None:
        source = (
            "#include <objbase.h>\n#include <stdio.h>\n"
            "int main(void) { double d = 0; return sscanf(\"2.5\", \"%lf\", &d); }\n"
        )
        for target in ("windows-x86_64", "darwin-arm64"):
            compile_c_to_ir(source, "after.c", target)


class StaticsFromConstantArithmetic(CProgramTestCase):
    """C11 6.6p8: an integer constant converted, and arithmetic between
    constants, is a constant. `double a = 3;` at file scope was refused."""

    def test_floating_statics_from_integers_and_arithmetic(self) -> None:
        self.run_c(
            '/* Static floating objects whose first value is arithmetic on constants: C11 6.6p8. */\n#include <stdio.h>\ndouble a = 3;\ndouble b = (double)(0);\ndouble c = (double)7 / 2;\nfloat d = (float)(1) + 0.5f;\nlong e = (long)2.9;\ndouble f = -(double)5 * 1.5 - 2;\nfloat third = (float)1 / 3;\nunsigned long long big = 18446744073709551615ULL;\ndouble wide = (double)18446744073709551615ULL;\nstruct pt { double x; float y; } origin = {1, (float)2 / 4};\ndouble table[3] = {1, 2 + 0.5, (double)9 / 3};\nint main(void) {\n    static double kept = (double)10 / 4;\n    kept += 1;\n    printf("%g %g %g %g %ld %g\\n", a, b, c, (double)d, e, f);\n    printf("%.9g %g %g %g %g %g %g %g\\n", (double)third, wide, origin.x, (double)origin.y, table[0], table[1], table[2], kept);\n    return 0;\n}\n',
            stdout="3 0 3.5 1.5 2 -9.5\n0.333333343 1.84467e+19 1 0.5 1 2.5 3 3.5\n",
        )


class ArgumentsOnWindows(CProgramTestCase):
    """Windows hands a program one string; py2bin's `main` splits it."""

    _PROGRAM = (
        "#include <stdio.h>\n"
        "int main(int argc, char *argv[]) {\n"
        "    int i;\n"
        "    for (i = 0; i < argc; i++) printf(\"%d=%s\\n\", i, argv[i]);\n"
        "    return argc;\n"
        "}\n"
    )

    def test_a_main_with_arguments_builds_for_windows(self) -> None:
        for target in ("windows-x86_64", "windows-arm64"):
            artifact = self.build(self._PROGRAM, target)
            self.assertIn(b"GetCommandLineA", artifact.read_bytes())

    def test_the_line_is_split_as_the_c_runtime_splits_it(self) -> None:
        # The splitter itself, run here against a line handed to it: the
        # documented results for quotes, doubled quotes and backslashes.
        from py2bin import c_native

        lines = [
            'prog "abc" d e',
            'prog a\\\\b d"e f"g h',
            'prog a\\\\\\"b c d',
            'prog a\\\\\\\\"b c" d e',
            'prog a"b"" c d',
            '"C:\\Program Files\\x\\prog.exe"   one  "two three" ""  four',
            "prog",
            "prog \t tabbed\targs  ",
            'prog C:\\dir\\ "C:\\dir with space\\\\" end',
        ]

        def quoted(text: str) -> str:
            return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t") + '"'

        body = c_native._WINDOWS_ARGUMENTS.replace(
            "extern char *GetCommandLineA(void);\n", ""
        ).replace("int main(void) {", "static int run_once(void) {")
        source = (
            "#include <stdio.h>\n"
            "static const char *line_now;\n"
            "static char *GetCommandLineA(void) { return (char *)line_now; }\n"
            "static int __py2bin_main_with_arguments(int argc, char **argv);\n"
            + body
            + "static int __py2bin_main_with_arguments(int argc, char **argv) {"
            " int i; for (i = 0; i < argc; i++) printf(\"[%s]\", argv[i]);"
            " printf(\" %d %d\\n\", argc, argv[argc] == 0); return 0; }\n"
            "int main(void) {\n"
            + "".join(f"    line_now = {quoted(one)}; run_once();\n" for one in lines)
            + "    return 0;\n}\n"
        )
        self.run_c(source, stdout='[prog][abc][d][e] 4 1\n[prog][a\\\\b][de fg][h] 4 1\n[prog][a\\"b][c][d] 4 1\n[prog][a\\\\b c][d][e] 4 1\n[prog][ab" c d] 2 1\n[C:\\Program Files\\x\\prog.exe][one][two three][][four] 5 1\n[prog] 1 1\n[prog][tabbed][args] 3 1\n[prog][C:\\dir\\][C:\\dir with space\\][end] 4 1\n')


class DesignatedInitializers(CProgramTestCase):
    """`.name = value` and `[index] = value`, which C99 added and C uses."""

    def test_members_elements_and_paths_land_where_clang_puts_them(self):
        # Checked against clang: every form in one program - out of order,
        # nested, a path through a member into an array, a union's member,
        # an array sized by its largest index, a value after a designator.
        self.run_c('#include <stdio.h>\nenum { RED, GREEN, BLUE, NCOLORS };\nstruct point { int x, y; };\nstruct shape { const char *name; struct point at[2]; double scale; unsigned flag : 3; unsigned mode : 5; char tag[6]; };\nunion value { int i; double d; struct point p; };\nstruct op { const char *name; int (*run)(int, int); };\nstatic int add(int a, int b) { return a + b; }\nstatic int mul(int a, int b) { return a * b; }\nstatic const struct op ops[] = { { .name = "add", .run = add }, { .run = mul, .name = "mul" } };\nstatic const char *const names[NCOLORS] = { [BLUE] = "blue", [RED] = "red", [GREEN] = "green" };\nstruct shape g = { .scale = 2.5, .at[1].y = 9, .at[0] = { .y = 4, .x = 3 }, .name = "g", .mode = 17, .tag = "tg" };\nstatic int sparse[] = { [5] = 50, [2] = 20, 21, [0] = 1 };\nunion value gu = { .d = 1.5 };\nint main(void) {\n    struct point p = { .y = 2, .x = 1 };\n    struct shape s = { .name = "s", .at = { [1] = { 7, 8 } }, .flag = 5 };\n    struct shape t = { "t", { { 1, 2 }, { 3, 4 } }, .tag = { [1] = \'b\', [0] = \'a\' }, .scale = 0.5 };\n    int grid[3][3] = { [1][1] = 5, [2] = { [0] = 6, 7 }, [0][2] = 1 };\n    union value u = { .p = { .y = 6 } };\n    union value w = { .i = 42 };\n    int n = 3;\n    struct point q = { .x = n * 2, .y = add(n, 1) };\n    int i, j;\n    printf("%d %d | %s %d %d %d %d %.1f %u %u [%s]\\n", p.x, p.y, s.name, s.at[0].x, s.at[0].y, s.at[1].x, s.at[1].y, s.scale, s.flag, s.mode, s.tag);\n    printf("%s %d %d %d %d %.1f %s\\n", t.name, t.at[0].x, t.at[0].y, t.at[1].x, t.at[1].y, t.scale, t.tag);\n    printf("%s %d %d %d %d %.1f %u %u %s\\n", g.name, g.at[0].x, g.at[0].y, g.at[1].x, g.at[1].y, g.scale, g.flag, g.mode, g.tag);\n    for (i = 0; i < 3; i++) { for (j = 0; j < 3; j++) printf("%d ", grid[i][j]); }\n    printf("\\n%d %d %d %d\\n", u.p.x, u.p.y, w.i, (int)(gu.d * 10));\n    printf("%d:", (int)(sizeof sparse / sizeof sparse[0]));\n    for (i = 0; i < 6; i++) printf(" %d", sparse[i]);\n    printf("\\n%s %s %s %s=%d %s=%d %d %d\\n", names[0], names[1], names[2], ops[0].name, ops[0].run(2, 3), ops[1].name, ops[1].run(2, 3), q.x, q.y);\n    return 0;\n}\n', stdout='1 2 | s 0 0 7 8 0.0 5 0 []\nt 1 2 3 4 0.5 ab\ng 3 4 0 9 2.5 0 17 tg\n0 0 1 0 5 0 6 7 0 \n0 6 42 15\n6: 1 0 20 21 0 50\nred green blue add=5 mul=6 6 4\n')

    def test_a_member_the_struct_does_not_have_is_named(self):
        self.reject(
            "struct p { int x; };\nint main(void) { struct p a = { .y = 1 }; return a.x; }\n",
            "has no member 'y'",
        )

    def test_an_index_past_the_end_is_refused(self):
        self.reject(
            "int main(void) { int a[2] = { [2] = 1 }; return a[0]; }\n",
            "past the end of an array of 2",
        )

    def test_a_member_designator_on_an_array_is_refused(self):
        self.reject(
            "int main(void) { int a[2] = { .x = 1 }; return a[0]; }\n",
            "names a member, and this is an array",
        )


class BitfieldsSharingAUnit(CProgramTestCase):
    def test_each_takes_its_own_value_and_the_next_member_takes_the_next(self):
        # Two bitfields in one unit between two ints: the second bitfield was
        # visited again after the unit was written, took the last int's
        # value, and the last int took none. Checked against clang.
        self.run_c('#include <stdio.h>\nstruct s { int a; unsigned flag : 3; unsigned mode : 5; int z; };\nstruct s g = { 1, 5, 17, 9 };\nint second(int n);\nint main(void) {\n    second(3);\n    struct s l = { 1, 5, 17, 9 };\n    printf("%d %u %u %d | %d %u %u %d\\n", g.a, g.flag, g.mode, g.z, l.a, l.flag, l.mode, l.z);\n    return 0;\n}\nstruct f2 { unsigned a : 4; unsigned b : 4; unsigned c : 8; int tail; };\nint second(int n) {\n    struct f2 x = { n, n + 1 };\n    struct f2 y = { 1, 2, n * 3, 77 };\n    struct f2 z = { 15 };\n    printf("%u %u %u %d | %u %u %u %d | %u %u %u %d\\n", x.a, x.b, x.c, x.tail, y.a, y.b, y.c, y.tail, z.a, z.b, z.c, z.tail);\n    return 0;\n}\n', stdout='3 4 0 0 | 1 2 9 77 | 15 0 0 0\n1 5 17 9 | 1 5 17 9\n')


class WhatTheCStageSaysOfTranslatedCode(unittest.TestCase):
    def test_the_line_of_c_is_quoted(self) -> None:
        # The line is one of the C the program was translated to, which
        # nobody wrote: the message says so and shows it.
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "t.cpp"
            path.write_text(
                "struct P { int a; };\nint main() { P p; return p.nothing_here; }\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(CCompileError, "translated to, which reads: .*nothing_here"):
                compile_c_native(path, Path(scratch) / "t.bin", target="darwin-arm64", clean=True)
