// A bitset built from a binary literal, printed, counted and shifted
#include <iostream>
#include <bitset>
int main() { std::bitset<8> b(0b10100101); std::cout << b << " " << b.count() << " " << b[0] << " " << (b << 1) << "\n"; return 0; }
