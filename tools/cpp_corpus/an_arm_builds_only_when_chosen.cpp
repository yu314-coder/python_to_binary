// Only the arm of `?:` that is chosen is evaluated, and what it builds is built then - in a declaration, an assignment, a nested arm and a member of what parentheses hold.
#include <cstdio>
#include <string>
struct R {
    int v;
    R(int a) : v(a) { printf("[R%d]", a); }
    bool ok() const { return v > 1; }
};
struct M { int v; M(int a) : v(a) {} };
M operator+(const M &a, const M &b) { printf("[+]"); return M(a.v + b.v); }
std::string name(int i) { printf("[name %d]", i); return "n" + std::to_string(i); }
int main() {
    bool a = false, b = true;
    int z = a ? (b ? R(4).v : 2) : (b && R(5).ok() ? R(6).v : 7);
    bool w = !(b && R(7).ok()) || (a ? R(8).ok() : R(9).ok());
    int x = 1;
    x += a ? R(10).v : 0;
    M m1(1), m2(2);
    int sum = a ? (m1 + m2).v : -1;
    std::size_t length = (a ? name(1) : name(2)).size() + 1;
    printf("\n%d %d %d %d %d\n", z, w, x, sum, (int)length);
    std::string chosen = b ? name(3) : std::string("none");
    printf("\n%s\n", chosen.c_str());
    return 0;
}
