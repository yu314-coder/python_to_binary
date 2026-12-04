// A set, a list, a string and a vector walked backwards
#include <cstdio>
#include <list>
#include <set>
#include <string>
#include <vector>
int main() {
    std::set<int> s = {3, 1, 2};
    for (auto it = s.rbegin(); it != s.rend(); ++it) printf("%d", *it);
    std::list<int> l = {7, 8, 9};
    for (auto it = l.rbegin(); it != l.rend(); ++it) printf("%d", *it);
    std::string t = "abc";
    for (auto it = t.rbegin(); it != t.rend(); ++it) printf("%c", *it);
    std::vector<int> v = {4, 5, 6};
    for (auto it = v.rbegin(); it != v.rend(); ++it) printf("%d", *it);
    printf("\n");
    return 0;
}
