// File-scope aggregates from brace lists, on structs that have methods: const, static, nested, an array
#include <cstdio>
struct P { int a, b; int sum() const { return a + b; } };
struct Q { int x; P p; int total() const { return x + p.sum(); } };
const Q file_q = {1, {5, 6}};
static Q counted = {2, {3, 4}};
const P file_p{3, 4};
Q plain{7, {8, 9}};
const P table[2] = {{1, 2}, {7, 8}};
int main() {
    counted.x += 10;
    printf("%d %d %d %d %d\n", file_q.total(), counted.total(), file_p.sum(), plain.total(), table[1].sum());
    return 0;
}
