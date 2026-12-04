// A program's own to_string for its struct, beside std::to_string, under using namespace std
#include <iostream>
#include <string>
using namespace std;
struct Point { int x, y; };
string to_string(Point p) { return "(" + to_string(p.x) + ", " + to_string(p.y) + ")"; }
int main() { Point p{3, 4}; cout << to_string(p) << " " << to_string(7) << "\n"; return 0; }
