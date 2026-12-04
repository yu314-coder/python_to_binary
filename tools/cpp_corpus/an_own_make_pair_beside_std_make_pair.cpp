// A program's own make_pair, beside std::make_pair
#include <cstdio>
#include <map>
struct P { int a, b; };
P make_pair(int a, int b) { P p; p.a = a * 10; p.b = b * 10; return p; }
int main() { P p = make_pair(1, 2); auto q = std::make_pair(3, 4); printf("%d %d %d %d\n", p.a, p.b, q.first, q.second); return 0; }
