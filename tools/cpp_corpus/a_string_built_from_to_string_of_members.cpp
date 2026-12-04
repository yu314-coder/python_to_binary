// A string built from to_string of a struct's members
#include <iostream>
#include <string>
struct Point { int x, y; };
std::string show(Point p) { return "(" + std::to_string(p.x) + ", " + std::to_string(p.y) + ")"; }
int main() { Point p{3, 4}; std::cout << show(p) << "\n"; return 0; }
