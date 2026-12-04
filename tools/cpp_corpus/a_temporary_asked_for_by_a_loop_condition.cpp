// A value bound to a const reference in a while, a do-while and a for condition: made again on every pass.
#include <cstdio>
template <typename T> struct Below { T limit; Below(T l) : limit(l) {} bool ok(const T &x) const { return x < limit; } };
static bool small(const int &x) { return x < 20; }
int main() {
    Below<int> b(10);
    int i = 0, steps = 0;
    while (b.ok(i * 2)) { ++i; ++steps; }
    int j = 0;
    do { ++j; } while (b.ok(j + 3));
    int k = 0;
    for (k = 0; small(k * 3); ++k) { }
    int m = 0;
    while (small(m + 15)) { ++m; }
    printf("%d %d %d %d %d\n", i, steps, j, k, m);
    return 0;
}
