// `V b = W(4, 5);` - a copy of the V part of a W, and the W taken apart.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
struct W : V { int y; W(int a, int b) : V(a), y(b) {} };
int main() { { V b = W(4, 5); printf("in %d\n", b.x); } printf("live %d\n", live); return 0; }
