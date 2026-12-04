// for (auto &d : data) over int data[][2], const rows, and a nested loop doubling int grid[2][3].
#include <cstdio>
int main() {
    int data[][2] = {{5, 1}, {2, 7}, {9, 0}};
    int s = 0;
    for (auto &d : data) s += d[0] * 10 + d[1];
    for (const auto &row : data) printf("%d,%d ", row[0], row[1]);
    int grid[2][3] = {{1, 2, 3}, {4, 5, 6}};
    for (auto &r : grid) for (int &x : r) x *= 2;
    printf("%d %d %d\n", s, grid[1][2], grid[0][0]);
    return 0;
}
