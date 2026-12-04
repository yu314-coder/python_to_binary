// An alias template a program defines from a trait
#include <iostream>
#include <type_traits>
template <class T> using bare_t = typename std::remove_reference<T>::type;
int main() { bare_t<int &> x = 5; bare_t<double> y = 2.5; std::cout << x << " " << y << "\n"; return 0; }
