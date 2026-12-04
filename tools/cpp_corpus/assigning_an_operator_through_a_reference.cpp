// b = r + a, where r is a local reference to a class.
#include <cstdio>
struct V { int x; V(int a) : x(a) {} V operator+(const V &o) const { return V(x + o.x); } };
int main() { V a(1); const V &r = a; V b(0); b = r + a; V c(0); c = a + a; printf("%d %d\n", b.x, c.x); return 0; }
