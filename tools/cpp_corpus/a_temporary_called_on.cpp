// `V t = twice(a).doubled();` - the first answer taken apart once the second is built.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
V twice(const V &a) { return V(a.x * 2); }
int main() { V a(3); { V t = twice(a).doubled(); printf("in %d\n", t.x); } printf("live %d\n", live); return 0; }
