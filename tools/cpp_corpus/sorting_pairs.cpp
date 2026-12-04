// A vector of pairs sorted by the pair's own order, and two elements compared.
#include <cstdio>
#include <vector>
#include <utility>
#include <algorithm>
int main() {
    std::vector<std::pair<int, int>> v = {{3, 1}, {1, 9}, {3, 0}, {2, 5}, {1, 2}};
    std::sort(v.begin(), v.end());
    for (auto &p : v) printf("(%d,%d)", p.first, p.second);
    printf(" %d %d\n", v[0] < v[1], v[1] == v[1]);
    return 0;
}
