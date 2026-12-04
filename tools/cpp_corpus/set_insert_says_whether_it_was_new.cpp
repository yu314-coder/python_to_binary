// !seen.insert(x).second counts repeats; try_emplace leaves a key alone.
#include <cstdio>
#include <set>
#include <map>
#include <string>
int main() {
    std::set<int> seen; int dup = 0;
    int xs[] = {3, 1, 3, 2, 1};
    for (int x : xs) if (!seen.insert(x).second) dup++;
    auto r = seen.insert(9);
    std::map<std::string, int> m; m["a"] = 1;
    auto [it, fresh] = m.try_emplace("a", 5);
    printf("%d %d %d %d %d %d\n", dup, (int)seen.size(), *r.first, r.second, it->second, fresh);
    return 0;
}
