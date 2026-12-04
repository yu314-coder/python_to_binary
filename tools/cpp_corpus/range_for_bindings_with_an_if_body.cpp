// range-for over bindings with an if as the body, braced and not
#include <cstdio>
#include <utility>
#include <vector>
int main() {
    std::vector<std::pair<int, int>> e = {{1, 2}, {3, 4}, {0, 9}};
    int s = 0;
    for (auto [v, w] : e) if (v < 3) s += w;
    for (auto [v, w] : e) { if (v < 3) { s += w; } }
    printf("%d\n", s);
    return 0;
}
