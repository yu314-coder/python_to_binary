// emplace_back and emplace on vectors of objects, of ints and of strings
#include <cstdio>
#include <string>
#include <vector>
struct P { int x; std::string name; P(int a, std::string n) : x(a), name(n) { printf("make %d\n", a); } P(const P &o) : x(o.x), name(o.name) { printf("copy %d\n", x); } ~P() { printf("gone %d\n", x); } };
int main() {
    std::vector<P> v;
    v.reserve(4);
    v.emplace_back(1, "one");
    P &two = v.emplace_back(2, "two");
    two.x = 22;
    std::vector<int> n;
    n.emplace_back(5); n.emplace_back(); n.emplace(n.begin(), 9);
    std::vector<std::string> s;
    s.emplace_back("abc"); s.emplace_back(3, 'z');
    printf("%zu %d %s %d | %d %d %d | %s %s\n", v.size(), v[1].x, v[0].name.c_str(), v[0].x, n[0], n[1], n[2], s[0].c_str(), s[1].c_str());
    return 0;
}
