// Two stream chains joined by the comma operator, on reference parameters
#include <iostream>
void f(const int &x) { std::cout << x << ' '; }
void g(const int &x, const double &y) { ((std::cout << x << ' '), (std::cout << y << ' ')); std::cout << '\n'; }
int main() { f(3); g(4, 2.5); return 0; }
