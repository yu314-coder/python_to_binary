// A function template printing its argument twice, two chains joined by a comma
#include <iostream>
template <typename T> void h(const T &x) { ((std::cout << x << ' '), (std::cout << x << ' ')); }
int main() { h(3); std::cout << '\n'; return 0; }
