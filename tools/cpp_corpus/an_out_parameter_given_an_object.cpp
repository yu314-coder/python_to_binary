// An object and a string handed back through reference parameters by assignment.
#include <cstdio>
#include <string>
struct V { int x; V(int a) : x(a) {} };
void set(V &t) { V z(5); t = z; }
void name(std::string &s) { std::string n = "abc"; s = n; }
int main() { V a(1); set(a); std::string s; name(s); printf("%d %s\n", a.x, s.c_str()); return 0; }
