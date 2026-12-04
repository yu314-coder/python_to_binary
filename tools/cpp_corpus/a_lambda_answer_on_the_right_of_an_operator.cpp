// A lambda's answer as the right operand of the class's operator+.
#include <cstdio>
struct P { int x, y; };
P operator+(const P &a, const P &b) { return P{a.x + b.x, a.y + b.y}; }
int main() { auto mk = [](int a) -> P { return P{a, a + 1}; }; P r{1, 1}; P s = r + mk(3); printf("%d %d\n", s.x, s.y); return 0; }
