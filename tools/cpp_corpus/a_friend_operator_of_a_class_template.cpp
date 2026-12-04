// A friend operator<< defined inside a class template, one copy per argument
#include <iostream>
template<int N>
class Bits {
public:
    int v;
    Bits(int x) : v(x) {}
    friend std::ostream &operator<<(std::ostream &os, const Bits &b) { os << "B" << N << ":" << b.v; return os; }
};
int main() { Bits<3> a(7); Bits<5> b(9); std::cout << a << " " << b << "\n"; return 0; }
