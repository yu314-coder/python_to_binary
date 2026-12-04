// A two-dimensional array of objects, elements added and compared by their operators.
#include <cstdio>
struct C {
    int v;
    C operator+(const C &o) const { C r; r.v = v + o.v; return r; }
    bool operator==(const C &o) const { return v == o.v; }
};
int main() {
    C grid[2][3];
    for (int i = 0; i < 2; ++i) { for (int j = 0; j < 3; ++j) { grid[i][j].v = i * 10 + j; } }
    C sum = grid[1][2] + grid[0][1];
    printf("%d %d %d\n", sum.v, grid[1][0].v, (int)(grid[0][0] == grid[0][0]));
    return 0;
}
