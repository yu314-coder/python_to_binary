// An array of objects with operators: pointers moved along it, elements added and compared.
#include <cstdio>
struct M {
    int v;
    M operator+(const M &o) const { M r; r.v = v + o.v; return r; }
    M operator*(int k) const { M r; r.v = v * k; return r; }
    bool operator<(const M &o) const { return v < o.v; }
};
static M total(const M *ms, int n) { M t; t.v = 0; for (int i = 0; i < n; ++i) { t = t + ms[i]; } return t; }
int main() {
    M ms[4];
    for (int i = 0; i < 4; ++i) { ms[i].v = 10 - i; }
    M *end = ms + 4;
    M *best = ms;
    for (M *p = ms + 1; p != end; ++p) { if (*p < *best) { best = p; } }
    M twice = ms[1] * 2;
    printf("%d %d %ld %d\n", total(ms, 4).v, best->v, (long)(best - ms), twice.v);
    return 0;
}
