// A lambda capturing a vector of vectors pushes a pair written as braces into one element
#include <cstdio>
#include <utility>
#include <vector>
int main() {
    std::vector<std::vector<std::pair<int, int>>> g(3);
    auto add = [&](int a, int b) { g[a].push_back({a, b}); };
    add(1, 5);
    printf("%d %d\n", g[1][0].first, g[1][0].second);
    return 0;
}
