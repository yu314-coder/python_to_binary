// auto [it, inserted] = m.insert(...), twice for one key, and emplace.
#include <cstdio>
#include <map>
#include <string>
int main() {
    std::map<std::string, int> m;
    auto [it, inserted] = m.insert({"a", 1});
    auto [it2, again] = m.insert({"a", 2});
    auto r = m.emplace("b", 3);
    printf("%d %d %d %d %d %d\n", it->second, inserted, it2->second, again, r.first->second, r.second);
    return 0;
}
