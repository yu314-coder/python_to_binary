// `P{5, 6}` written as an operand - of `<<`, `+` and `==` - is an object built from the list, not a block.
#include <iostream>
struct P { int x, y; };
std::ostream &operator<<(std::ostream &os, const P &p) { return os << "(" << p.x << "," << p.y << ")"; }
P operator+(const P &a, const P &b) { return P{a.x + b.x, a.y + b.y}; }
bool operator==(const P &a, const P &b) { return a.x == b.x && a.y == b.y; }
int f() { std::cout << "[f]"; return 7; }
int main() {
    P p{3, 4};
    std::cout << p << " and " << P{5, 6} << std::endl;
    std::cout << "a" << P{f(), 6} << std::endl;
    P t = P{1, 1} + P{2, 2};
    bool same = P{3, 3} == t;
    std::cout << t << " " << same << std::endl;
    return 0;
}
