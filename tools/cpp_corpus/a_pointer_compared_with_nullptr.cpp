// A pointer to a class with operator== compared with nullptr, 0 and another pointer.
#include <cstdio>
struct V {
    int x;
    bool operator==(const V &o) const { printf("eq "); return x == o.x; }
    bool operator!=(const V &o) const { printf("ne "); return x != o.x; }
};
int main() {
    V a; a.x = 3;
    V *p = &a;
    V *q = nullptr;
    V *r = 0;
    printf("%d %d %d %d %d\n", (int)(p == nullptr), (int)(q == nullptr), (int)(p != q), (int)(r == q), (int)(p == &a));
    if (q) { printf("q\n"); }
    if (!q && p) { printf("ok\n"); }
    return 0;
}
