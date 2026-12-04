// range-for by reference over a row of a vector, of an array, and an element of an array
#include <cstdio>
#include <vector>
int main() {
    std::vector<std::vector<int>> g = {{1, 2, 3}, {4, 5}};
    for (auto &x : g[1]) x = x * 10;
    int grid[2][3] = {{1, 2, 3}, {4, 5, 6}};
    int sum = 0;
    for (int v : grid[1]) sum += v;
    std::vector<int> rows[2] = {{7, 8}, {9}};
    for (auto &r : rows[0]) r++;
    printf("%d %d %d %d %d\n", g[1][0], g[1][1], sum, rows[0][0], rows[0][1]);
    return 0;
}
