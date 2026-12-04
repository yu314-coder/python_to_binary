// A lambda with no written return type that answers P{...}, in operators on both sides.
#include <cstdio>
struct P { int x, y; };
P operator+(const P &a, const P &b) { return P{a.x + b.x, a.y + b.y}; }
int main() { auto mk = [](int a) { return P{a, a * 2}; }; P r{1, 1}; P s = r + mk(3); P t = mk(1) + mk(2); printf("%d %d %d %d\n", s.x, s.y, t.x, t.y); return 0; }
