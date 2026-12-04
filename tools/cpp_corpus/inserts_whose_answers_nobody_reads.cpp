// insert and emplace on sets and maps, some in arrays, their answers thrown away
#include <cstdio>
#include <set>
#include <map>
int main() {
    std::set<int> b[2];
    b[0].insert(3); b[0].insert(1); b[1].insert(7);
    std::set<int> s; s.insert(4);
    std::map<int, int> m[1]; m[0].insert({1, 2}); m[0].emplace(5, 6);
    printf("%zu %zu %zu %zu\n", b[0].size(), b[1].size(), s.size(), m[0].size());
    return 0;
}
