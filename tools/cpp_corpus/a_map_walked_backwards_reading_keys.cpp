// A map walked backwards, reading only each element's key
#include <cstdio>
#include <map>
#include <utility>
int main() {
    std::map<int, std::pair<int, int>> m;
    m[10] = {1, 2};
    m[20] = {3, 4};
    for (auto p = m.rbegin(); p != m.rend(); ++p) printf("%d ", p->first);
    printf("| %zu\n", m.size());
    return 0;
}
