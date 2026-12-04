// emplace_back with constructor arguments, map emplace and try_emplace, and insert's binding
#include <iostream>
#include <map>
#include <string>
#include <vector>
struct P { int x; std::string name; P(int a, std::string n) : x(a), name(n) {} };
int main() {
    std::vector<P> v; v.emplace_back(1, "a"); v.emplace_back(2, "b");
    std::map<std::string, int> m;
    m.emplace("k", 1); m.try_emplace("k", 9); m.try_emplace("j", 3);
    auto [it, inserted] = m.insert({"z", 26});
    std::cout << v[1].name << v.size() << " " << m["k"] << m["j"] << " " << it->second << inserted << "\n";
    return 0;
}
