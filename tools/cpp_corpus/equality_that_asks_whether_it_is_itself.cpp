// operator== that first asks `this == &o`: an address comparison, not a call of itself.
#include <cstdio>
struct Id {
    int v;
    bool operator==(const Id &o) const { return this == &o || v == o.v; }
    bool operator!=(const Id &o) const { return !(*this == o); }
    bool operator<(const Id &o) const { return v < o.v; }
    const Id *self() const { return this; }
};
int main() {
    Id a; a.v = 1; Id b; b.v = 2; Id c; c.v = 1;
    printf("%d %d %d %d %d\n", (int)(a == a), (int)(a == c), (int)(a != b), (int)(a < b), (int)(a.self() == &a));
    return 0;
}
