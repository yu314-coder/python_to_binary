// m[{2, 1}] on a map keyed by pairs, and a set of pairs from a brace list.
#include <cstdio>
#include <map>
#include <set>
#include <utility>
int main() {
    std::map<std::pair<int, int>, int> m;
    m[{2, 1}] = 5; m[{1, 7}] = 3; m[{2, 0}] = 9; m[{1, 7}] += 1;
    for (auto &kv : m) printf("(%d,%d)=%d ", kv.first.first, kv.first.second, kv.second);
    std::set<std::pair<int, int>> s = {{5, 5}, {1, 2}, {5, 1}};
    printf("| %d %d\n", (int)s.size(), s.begin()->second);
    return 0;
}
