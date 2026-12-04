// set, multiset, map and multimap: insert, find, bounds, erase, reverse walks and at
#include <cstdio>
#include <functional>
#include <map>
#include <set>
#include <string>
#include <vector>
int main() {
    std::set<int> s;
    for (int x : {5, 1, 9, 3, 7, 3, 1}) s.insert(x);
    auto [it, fresh] = s.insert(4);
    auto again = s.insert(4);
    printf("%zu %d %d %d |", s.size(), *it, (int)fresh, (int)again.second);
    for (int x : s) printf(" %d", x);
    printf(" | %d %d %d %d", *s.begin(), *s.rbegin(), *s.lower_bound(6), *s.upper_bound(7));
    printf(" | %zu %zu %d\n", s.count(3), s.count(2), (int)(s.find(8) == s.end()));
    s.erase(3); s.erase(s.find(9));
    for (auto i = s.begin(); i != s.end(); ) { if (*i % 2 == 0) i = s.erase(i); else ++i; }
    for (int x : s) printf("%d ", x);
    std::set<int, std::greater<int>> down = {4, 8, 2};
    for (int x : down) printf("[%d]", x);
    std::multiset<std::string> words = {"b", "a", "b", "c", "b"};
    printf(" %zu %zu", words.size(), words.count("b"));
    words.erase(words.find("b"));
    printf(" %zu", words.count("b"));
    words.erase("b");
    printf(" %zu %s\n", words.size(), words.begin()->c_str());
    std::map<std::string, std::vector<int>> groups;
    groups["odd"].push_back(1); groups["even"].push_back(2); groups["odd"].push_back(3);
    for (auto &[name, list] : groups) printf("%s=%zu ", name.c_str(), list.size());
    std::map<int, int> m = {{3, 30}, {1, 10}, {2, 20}};
    m.erase(2);
    m.insert({5, 50}); m.emplace(4, 40); m.try_emplace(4, 99); m.insert_or_assign(1, 11);
    for (auto p = m.rbegin(); p != m.rend(); ++p) printf("(%d,%d)", p->first, p->second);
    printf(" %d %zu\n", m.lower_bound(2)->first, m.count(4));
    std::multimap<int, char> mm;
    mm.insert({2, 'b'}); mm.insert({1, 'a'}); mm.insert({2, 'c'}); mm.emplace(2, 'd');
    auto range = mm.equal_range(2);
    for (auto q = range.first; q != range.second; ++q) printf("%c", q->second);
    std::map<int, int> copy = m;
    copy[1] = 0;
    printf(" %d %d %zu\n", m[1], copy[1], mm.size());
    try { m.at(42); } catch (const std::out_of_range &e) { printf("%s\n", e.what()); }
    return 0;
}
