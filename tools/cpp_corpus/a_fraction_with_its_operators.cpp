// A fraction class with +, +=, <, == and a friend operator<<, the += written through *this.
#include <iostream>
struct Frac {
    long n, d;
    Frac(long a, long b = 1) : n(a), d(b) {}
    Frac operator+(const Frac &o) const { return Frac(n * o.d + o.n * d, d * o.d); }
    Frac &operator+=(const Frac &o) { *this = *this + o; return *this; }
    bool operator<(const Frac &o) const { return n * o.d < o.n * d; }
    bool operator==(const Frac &o) const { return n * o.d == o.n * d; }
    friend std::ostream &operator<<(std::ostream &os, const Frac &f) { return os << f.n << '/' << f.d; }
};
int main() { Frac a(1, 2), b(1, 3); Frac c = a + b; c += Frac(1); std::cout << c << " " << (a < b) << (Frac(2, 4) == a) << "\n"; return 0; }
