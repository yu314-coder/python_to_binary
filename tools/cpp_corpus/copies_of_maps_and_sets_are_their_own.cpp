// A copied map or set is its own: changing the copy leaves the original
#include <cstdio>
#include <map>
#include <set>
#include <string>
int main() {
    std::map<int, int> a; a[1] = 1;
    std::map<int, int> b = a;
    b[1] = 5; b[2] = 2;
    std::set<std::string> s; s.insert("x");
    std::set<std::string> t = s;
    t.insert("y");
    printf("%d %zu %d %zu | %zu %zu\n", a[1], a.size(), b[1], b.size(), s.size(), t.size());
    return 0;
}
