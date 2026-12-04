// `v.push_back(twice(a))` - the answer copied in and taken apart at the end of the statement.
#include <cstdio>
static int live = 0;
struct V { int x; V() : x(0) { live++; printf("default\n"); } V(int v) : x(v) { live++; printf("make %d\n", x); }
    V(const V &o) : x(o.x) { live++; printf("copy %d\n", x); } V &operator=(const V &o) { x = o.x; printf("assign %d\n", x); return *this; }
    ~V() { live--; printf("drop %d\n", x); }
    V doubled() const { return V(x * 2); } V operator+(const V &o) const { return V(x + o.x); } };
#include <vector>
V twice(const V &a) { return V(a.x * 2); }
int main() { V a(3); { std::vector<V> v; v.reserve(4); v.push_back(twice(a)); v.push_back(V(5)); printf("size %d\n", (int)v.size()); } printf("live %d\n", live); return 0; }
