// for (auto &[k, v] : m) writing through, and a pair taken apart.
#include <cstdio>
#include <map>
#include <string>
#include <utility>
int main() {
    std::map<std::string, int> m;
    m["one"] = 1; m["two"] = 2;
    for (auto &[k, v] : m) { v *= 10; }
    for (const auto &[k, v] : m) { printf("%s=%d ", k.c_str(), v); }
    std::pair<int, double> pr(3, 2.5);
    auto [i, d] = pr;
    printf("%d %.1f\n", i, d);
    return 0;
}
