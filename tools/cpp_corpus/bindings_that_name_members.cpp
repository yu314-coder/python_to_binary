// auto & bindings write through to the object; auto bindings belong to one copy of it.
#include <cstdio>
#include <utility>
struct P { int a; double b; };
int main() { P p; p.a = 1; p.b = 2.5; auto &[x, y] = p; x = 7; y *= 2; auto [c, d] = p; c = 100; std::pair<int, int> q(3, 4); auto &[f, s] = q; f += 10; printf("%d %.1f %d %d %d\n", p.a, p.b, c, q.first, s); return 0; }
