// Two temporaries handed to a function are taken apart at the end of the statement, not of the scope.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
int take(const V &v) { return v.x; }
int main() { int n = take(V(7)) + take(V(8)); printf("n %d live %d\n", n, live); return 0; }
