// A local static with a string member, given a list: built on the first call and kept
#include <cstdio>
#include <string>
struct S { std::string name; int n; };
int bump() { static S s = {"x", 1}; s.n += 1; s.name += "y"; return s.n * 100 + (int)s.name.size(); }
int main() { bump(); bump(); printf("%d\n", bump()); return 0; }
