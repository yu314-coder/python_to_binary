// `if (k < 0) return V(0); return V(k * 3);` - each built in the caller's room.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
V pick(int k) { if (k < 0) return V(0); return V(k * 3); }
int main() { { V p = pick(2); V q = pick(-1); printf("in %d %d\n", p.x, q.x); } printf("live %d\n", live); return 0; }
