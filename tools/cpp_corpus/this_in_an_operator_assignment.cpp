// operator+= written as *this = *this + o: the object a method runs on, as an operand.
#include <cstdio>
struct F { long n; F(long a) : n(a) {} F operator+(const F &o) const { return F(n + o.n); } F &operator+=(const F &o) { *this = *this + o; return *this; } };
int main() { F a(1); a += F(2); printf("%ld\n", a.n); return 0; }
