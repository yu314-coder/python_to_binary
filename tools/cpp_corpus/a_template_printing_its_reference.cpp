// A template printing what its reference parameter names: each copy prints its own type, not the first copy's.
#include <iostream>
template <typename T> void h(const T &x) { std::cout << x << ' '; }
int main() { h(3); h(2.5); h('c'); std::cout << '\n'; return 0; }
