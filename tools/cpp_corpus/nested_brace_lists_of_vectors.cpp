// Vectors of vectors from nested brace lists, both spellings
#include <cstdio>
#include <vector>
int main() {
    std::vector<std::vector<int>> g{{1, 2, 3}, {4, 5}};
    std::vector<std::vector<int>> h = {{2, 9}};
    printf("%zu %zu %d %d %zu %d\n", g[0].size(), g[1].size(), g[1][0], g[1][1], h[0].size(), h[0][1]);
    return 0;
}
