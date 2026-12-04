// A comparator class built in place for sort, and a call operator whose answer is called again.
#include <iostream>
#include <vector>
#include <algorithm>
#include <string>
struct ByLength { bool operator()(const std::string &a, const std::string &b) const { return a.size() < b.size(); } };
struct Wrap { std::string operator()(const std::string &s) const { return "[" + s + "]"; } };
int main() {
    std::vector<std::string> v = {"ccc", "a", "bb"};
    std::sort(v.begin(), v.end(), ByLength());
    Wrap w;
    for (const auto &s : v) std::cout << w(s);
    std::cout << " " << w(w("x")) << "\n";
    return 0;
}
