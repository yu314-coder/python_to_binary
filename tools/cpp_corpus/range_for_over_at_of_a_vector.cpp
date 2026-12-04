// range-for over g.at(u), binding each pair
#include <cstdio>
#include <utility>
#include <vector>
int main() {
    std::vector<std::vector<std::pair<int, int>>> g(2);
    g[0].push_back({1, 2}); g[0].push_back({0, 5});
    std::vector<int> out;
    int u = 0;
    for (auto [v, w] : g.at(u)) if (v < 3) { out.push_back(w); }
    printf("%zu %d\n", out.size(), out[1]);
    return 0;
}
