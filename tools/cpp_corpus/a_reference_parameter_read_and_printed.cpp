// A reference parameter read from a string stream and written to cout.
#include <iostream>
#include <sstream>
void show(int &x) { std::cout << x << "\n"; }
void read(int &x) { std::istringstream in("7"); in >> x; }
int main() { int a = 0; read(a); show(a); return 0; }
