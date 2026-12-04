// A class's operator() that answers an object, read in a declaration and through a member.
#include <cstdio>
struct P { int x, y; };
struct Make { P operator()(int a) const { return P{a, a + 1}; } };
int main() { Make mk; P r = mk(1); printf("%d %d %d\n", r.x, r.y, mk(2).y); return 0; }
