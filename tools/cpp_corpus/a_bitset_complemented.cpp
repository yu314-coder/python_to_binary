// ~ on a bitset, held and printed
#include <bitset>
#include <iostream>
int main() { std::bitset<8> a(5); std::bitset<8> c = ~a; std::cout << c << "\n"; return 0; }
