// A class built with = from a name, an expression and a literal, and a string from an operator.
#include <cstdio>
#include <string>
struct W { int v; W(int x) : v(x * 10) {} };
int main() { int x = 4; W a = x; W b = x / 2; W c = 7; std::string s = std::string("ab") + "c"; printf("%d %d %d %s\n", a.v, b.v, c.v, s.c_str()); return 0; }
