// `new (room) V(k)` in a class with a copy constructor beside the one taking `int`.
#include <cstdio>
#include <new>
#include <cstdlib>
struct V { int x; V(int v) : x(v) { printf("make %d\n", x); } V(const V &o) : x(o.x) { printf("copy %d\n", x); } ~V() { printf("drop %d\n", x); } };
struct M { int base; void fill(V *room, int k) { new (room) V(base + k); } };
void fill(V *room, int k) { new (room) V(k * 2); }
int main() { V *a = (V *)malloc(sizeof(V)); V *b = (V *)malloc(sizeof(V)); M m{100}; m.fill(a, 1); fill(b, 2);
    printf("%d %d\n", (a)->x, (b)->x); a->~V(); b->~V(); return 0; }
