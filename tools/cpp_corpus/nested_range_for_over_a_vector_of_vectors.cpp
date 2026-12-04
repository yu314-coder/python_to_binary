// A brace-initialised vector of vectors walked twice by nested range-fors without braces.
#include <cstdio>
#include <vector>
int main() {
    std::vector<std::vector<int>> vv = {{1, 2, 3}, {4, 5, 6}};
    for (auto &r : vv) for (int &x : r) x *= 2;
    int t = 0;
    for (const auto &r : vv) for (int x : r) t += x;
    printf("%d %d\n", vv[1][2], t);
    return 0;
}
