/* Bitfields sharing a storage unit each take their own value from the braces, constant or not. */
#include <stdio.h>
struct s { int a; unsigned flag : 3; unsigned mode : 5; int z; };
struct s g = { 1, 5, 17, 9 };
int second(int n);
int main(void) {
    second(3);
    struct s l = { 1, 5, 17, 9 };
    printf("%d %u %u %d | %d %u %u %d\n", g.a, g.flag, g.mode, g.z, l.a, l.flag, l.mode, l.z);
    return 0;
}
struct f2 { unsigned a : 4; unsigned b : 4; unsigned c : 8; int tail; };
int second(int n) {
    struct f2 x = { n, n + 1 };
    struct f2 y = { 1, 2, n * 3, 77 };
    struct f2 z = { 15 };
    printf("%u %u %u %d | %u %u %u %d | %u %u %u %d\n", x.a, x.b, x.c, x.tail, y.a, y.b, y.c, y.tail, z.a, z.b, z.c, z.tail);
    return 0;
}
