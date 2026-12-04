// A parameter taken by value and returned: copied out, and the parameter taken apart.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
V pass(V p) { p.x += 10; return p; }
int main() { V a(1); { V r = pass(a); printf("in %d %d\n", r.x, a.x); } printf("live %d\n", live); return 0; }
