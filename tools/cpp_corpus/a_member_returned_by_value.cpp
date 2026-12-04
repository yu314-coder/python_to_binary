// A method answering a member by value: a copy, and both taken apart.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
struct Box { V held; Box() : held(9) {} V get() const { return held; } };
int main() { { Box b; V w = b.get(); printf("in %d\n", w.x); } printf("live %d\n", live); return 0; }
