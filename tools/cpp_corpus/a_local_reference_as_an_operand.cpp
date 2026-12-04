// const V &r = v; r + v and v + r through the class's operator+.
#include <cstdio>
struct V { int x; V(int a) : x(a) {} V operator+(const V &o) const { return V(x + o.x); } };
int main() { V v(2); const V &r = v; V t = r + v; V u = v + r; printf("%d %d\n", t.x, u.x); return 0; }
