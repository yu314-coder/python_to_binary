// conditional chosen by a literal
#include <iostream>
#include <type_traits>
int main() { std::conditional<true, long, short>::type a = 40; std::conditional_t<false, long, short> b = 7; std::cout << a << " " << b << " " << sizeof(a) << sizeof(b) << "\n"; return 0; }
