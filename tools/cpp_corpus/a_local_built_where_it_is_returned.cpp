// Every `return` names the same local, so the local is the caller's object: no copy, as clang builds it.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
V make(int k) { V t(k); t.x++; return t; }
int main() { { V m = make(4); printf("in %d\n", m.x); } printf("live %d\n", live); return 0; }
