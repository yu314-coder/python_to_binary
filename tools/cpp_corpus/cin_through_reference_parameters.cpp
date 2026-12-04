// A function reads into the int and the string it was handed by reference.
#include <iostream>
#include <string>
void read(int &x, std::string &s) { std::cin >> x >> s; }
int main() { int a = 0; std::string w; read(a, w); std::cout << a << w << "\n"; return 0; }
