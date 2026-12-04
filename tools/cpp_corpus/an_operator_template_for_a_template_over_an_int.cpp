// An operator<< template written once for every copy of a class template over an int
#include <iostream>
template<int N>
class Bits {
public:
    int v;
    Bits(int x) : v(x) {}
};
template<int N>
std::ostream &operator<<(std::ostream &os, const Bits<N> &b) { os << "B" << N << ":" << b.v; return os; }
int main() { Bits<3> a(7); Bits<5> b(9); std::cout << a << " " << b << "\n"; return 0; }
