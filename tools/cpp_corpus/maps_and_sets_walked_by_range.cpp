// A map of ints, a map of strings and a set, each walked by range-for in key order.
#include <cstdio>
#include <map>
#include <set>
#include <string>
int main() {
    std::map<int, int> m;
    m[30] = 3; m[10] = 1; m[20] = 2;
    int sum = 0;
    for (auto &kv : m) { sum += kv.first * kv.second; }
    std::map<std::string, int> w;
    w["b"] = 2; w["a"] = 1;
    for (const auto &kv : w) { printf("%s=%d ", kv.first.c_str(), kv.second); }
    std::set<int> s; s.insert(5); s.insert(2); s.insert(9);
    for (int x : s) { printf("%d ", x); }
    printf("%d %lu\n", sum, m.size());
    return 0;
}
