// A map walked backwards, whose values have a first of their own
#include <cstdio>
#include <map>
#include <utility>
int main() {
    std::map<int, std::pair<int, int>> m;
    m[10] = {1, 2};
    m[20] = {3, 4};
    for (auto p = m.rbegin(); p != m.rend(); ++p) printf("%d:%d ", p->first, p->second.first);
    printf("| %zu\n", m.size());
    return 0;
}
