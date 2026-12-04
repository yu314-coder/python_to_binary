// An operator<< declared with <ostream>, <istream> and <ios>, answering the stream from a chain.
#include <ostream>
#include <istream>
#include <ios>
#include <iostream>
struct P { int x; };
std::ostream &operator<<(std::ostream &o, const P &p) { return o << "P(" << p.x << ")"; }
int main() { P p; p.x = 3; std::cout << p << std::endl; return 0; }
