// An overload chosen by a bool literal
#include <iostream>
void show(int) { std::cout << "int "; }
void show(bool) { std::cout << "bool "; }
int main() { show(true); show(1); bool b = false; show(b); std::cout << "\n"; return 0; }
