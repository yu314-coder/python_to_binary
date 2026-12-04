// Const aggregates from braces: locals, file-scope ones, arrays, through const methods and references
#include <cstdio>
struct P { int a, b; int sum() const { return a + b; } };
struct Q { int x; P p; };
static int total(const P &p) { return p.a * 10 + p.b; }
const P file_p{3, 4};
const P file_qp{5, 6};
const P table[2] = {{1, 2}, {7, 8}};
int main() {
    const P p{1, 2};
    const Q q{9, {2, 3}};
    volatile int v{4};
    const int xs[3]{1, 2, 3};
    printf("%d %d %d %d\n", p.sum(), total(p), q.p.sum(), total(q.p));
    printf("%d %d %d %d\n", file_p.sum(), total(file_qp), table[1].sum(), (int)v + xs[2]);
    return 0;
}
