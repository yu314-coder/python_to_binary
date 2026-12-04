// A class with operator~ and operator!, each used as an operand
#include <cstdio>
struct M { int v; M(int x) : v(x) {} M operator~() const { return M(~v); } bool operator!() const { return v == 0; } };
int main() { M a(5); M b = ~a; printf("%d %d %d\n", b.v, (~a).v, (int)!a); return 0; }
