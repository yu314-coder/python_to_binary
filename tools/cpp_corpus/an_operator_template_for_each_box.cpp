// An operator<< template for each copy of Box<T>
#include <iostream>
template<typename T>
struct Box { T v; };
template<typename T>
std::ostream &operator<<(std::ostream &os, const Box<T> &b) { os << "[" << b.v << "]"; return os; }
int main() { Box<int> a{7}; Box<double> b{2.5}; std::cout << a << " " << b << "\n"; return 0; }
