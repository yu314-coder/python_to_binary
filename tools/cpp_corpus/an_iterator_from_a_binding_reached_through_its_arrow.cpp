// An iterator a structured binding names, reached through its arrow and printed
#include <iostream>
#include <map>
#include <set>
#include <string>
int main() {
    std::map<std::string, int> m;
    m.emplace("k", 1);
    m.try_emplace("k", 9);
    auto [it, inserted] = m.insert({"z", 26});
    std::cout << it->first << " " << it->second << " " << inserted << "\n";
    auto [again, fresh] = m.insert({"z", 40});
    std::cout << again->second << fresh << " " << m.size() << "\n";
    std::set<int> s;
    auto [where, added] = s.insert(7);
    std::cout << *where << added << "\n";
    return 0;
}
