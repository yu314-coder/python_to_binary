// auto [x, y] copies the object once and each binding is a member of that copy; map entries bound by range-for.
#include <cstdio>
#include <map>
#include <string>
#include <utility>
struct T { int v; T(int x) : v(x) {} T(const T &o) : v(o.v) { printf("copy %d\n", v); } ~T() {} };
struct Two { T a; T b; Two(int i, int j) : a(i), b(j) {} };
int main() {
    Two two(1, 2);
    printf("--\n");
    auto [x, y] = two;
    printf("-- %d %d\n", x.v, y.v);
    auto &[r, s] = two;
    r.v = 50;
    printf("%d %d\n", two.a.v, s.v);
    std::map<int, std::string> m;
    m[2] = "b"; m[1] = "a";
    for (auto &[key, text] : m) { text += "!"; }
    for (const auto &[key, text] : m) { printf("%d%s ", key, text.c_str()); }
    printf("\n");
    return 0;
}
