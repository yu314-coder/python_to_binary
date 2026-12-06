/* `.name = value` and `[index] = value`: out of order, nested, through a path, in a union, sizing an array. */
#include <stdio.h>
enum { RED, GREEN, BLUE, NCOLORS };
struct point { int x, y; };
struct shape { const char *name; struct point at[2]; double scale; unsigned flag : 3; unsigned mode : 5; char tag[6]; };
union value { int i; double d; struct point p; };
struct op { const char *name; int (*run)(int, int); };
static int add(int a, int b) { return a + b; }
static int mul(int a, int b) { return a * b; }
static const struct op ops[] = { { .name = "add", .run = add }, { .run = mul, .name = "mul" } };
static const char *const names[NCOLORS] = { [BLUE] = "blue", [RED] = "red", [GREEN] = "green" };
struct shape g = { .scale = 2.5, .at[1].y = 9, .at[0] = { .y = 4, .x = 3 }, .name = "g", .mode = 17, .tag = "tg" };
static int sparse[] = { [5] = 50, [2] = 20, 21, [0] = 1 };
union value gu = { .d = 1.5 };
int main(void) {
    struct point p = { .y = 2, .x = 1 };
    struct shape s = { .name = "s", .at = { [1] = { 7, 8 } }, .flag = 5 };
    struct shape t = { "t", { { 1, 2 }, { 3, 4 } }, .tag = { [1] = 'b', [0] = 'a' }, .scale = 0.5 };
    int grid[3][3] = { [1][1] = 5, [2] = { [0] = 6, 7 }, [0][2] = 1 };
    union value u = { .p = { .y = 6 } };
    union value w = { .i = 42 };
    int n = 3;
    struct point q = { .x = n * 2, .y = add(n, 1) };
    int i, j;
    printf("%d %d | %s %d %d %d %d %.1f %u %u [%s]\n", p.x, p.y, s.name, s.at[0].x, s.at[0].y, s.at[1].x, s.at[1].y, s.scale, s.flag, s.mode, s.tag);
    printf("%s %d %d %d %d %.1f %s\n", t.name, t.at[0].x, t.at[0].y, t.at[1].x, t.at[1].y, t.scale, t.tag);
    printf("%s %d %d %d %d %.1f %u %u %s\n", g.name, g.at[0].x, g.at[0].y, g.at[1].x, g.at[1].y, g.scale, g.flag, g.mode, g.tag);
    for (i = 0; i < 3; i++) { for (j = 0; j < 3; j++) printf("%d ", grid[i][j]); }
    printf("\n%d %d %d %d\n", u.p.x, u.p.y, w.i, (int)(gu.d * 10));
    printf("%d:", (int)(sizeof sparse / sizeof sparse[0]));
    for (i = 0; i < 6; i++) printf(" %d", sparse[i]);
    printf("\n%s %s %s %s=%d %s=%d %d %d\n", names[0], names[1], names[2], ops[0].name, ops[0].run(2, 3), ops[1].name, ops[1].run(2, 3), q.x, q.y);
    return 0;
}
