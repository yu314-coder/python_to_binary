// The guard a copy assignment opens with compares two addresses, not two objects.
#include <cstdio>
struct V {
    int x;
    int copies;
    V() : x(0), copies(0) {}
    bool operator==(const V &o) const { printf("eq "); return x == o.x; }
    bool operator!=(const V &o) const { printf("ne "); return x != o.x; }
    V &operator=(const V &o) {
        if (this != &o) { x = o.x; copies = copies + 1; }
        return *this;
    }
    bool same(const V &o) const { return this == &o; }
};
int main() {
    V a, b;
    a.x = 1; b.x = 1;
    a = b;
    a = a;
    printf("%d %d %d %d\n", a.copies, (int)a.same(a), (int)a.same(b), (int)(a == b));
    return 0;
}
