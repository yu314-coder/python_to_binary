// range-for over g[u] with an if body, inside a while loop
#include <cstdio>
#include <utility>
#include <vector>
int main() {
    std::vector<std::vector<std::pair<int, int>>> g(2);
    g[0].push_back({1, 2}); g[0].push_back({0, 5});
    std::vector<std::pair<int, int>> out;
    int u = 0, n = 2;
    while (n-- > 0) {
        for (auto [v, w] : g[u]) if (v < 3) { out.push_back({w, v}); }
    }
    printf("%zu %d\n", out.size(), out[1].first);
    return 0;
}
