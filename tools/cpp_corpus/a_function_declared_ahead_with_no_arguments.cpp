// `std::string third();` at file scope declares a function; it is not an object built with no arguments.
#include <iostream>
#include <string>
#include <vector>
std::string third();
std::vector<int> numbers();
struct P { int a; P() : a(7) {} };
P make();
int main() { std::cout << third() << " " << numbers().size() << " " << make().a << "\n"; return 0; }
std::string third() { return "three"; }
std::vector<int> numbers() { std::vector<int> v; v.push_back(1); return v; }
P make() { return P(); }
