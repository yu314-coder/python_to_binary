// void bump(V &t, const V &d) { t = t + d; } - a parameter by reference given a new value.
#include <cstdio>
struct V { int x; V(int a) : x(a) {} V operator+(const V &o) const { return V(x + o.x); } };
void bump(V &t, const V &d) { t = t + d; }
int main() { V a(1); bump(a, V(5)); printf("%d\n", a.x); return 0; }
