/* Static floating objects whose first value is arithmetic on constants: C11 6.6p8. */
#include <stdio.h>
double a = 3;
double b = (double)(0);
double c = (double)7 / 2;
float d = (float)(1) + 0.5f;
long e = (long)2.9;
double f = -(double)5 * 1.5 - 2;
float third = (float)1 / 3;
unsigned long long big = 18446744073709551615ULL;
double wide = (double)18446744073709551615ULL;
struct pt { double x; float y; } origin = {1, (float)2 / 4};
double table[3] = {1, 2 + 0.5, (double)9 / 3};
int main(void) {
    static double kept = (double)10 / 4;
    kept += 1;
    printf("%g %g %g %g %ld %g\n", a, b, c, (double)d, e, f);
    printf("%.9g %g %g %g %g %g %g %g\n", (double)third, wide, origin.x, (double)origin.y, table[0], table[1], table[2], kept);
    return 0;
}
