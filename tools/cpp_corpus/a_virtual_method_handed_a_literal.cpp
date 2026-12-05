// A virtual method taking a `const string &`, called through a reference to the base with a literal.
#include <iostream>
#include <string>
using namespace std;
struct B { virtual ~B() {} virtual string pad(const string &s, int n) const { return s + string(n, '.'); } };
struct D : B { string pad(const string &s, int n) const override { return s; } };
int main() { D d; B &b = d; cout << b.pad("ab", 2) << "\n"; return 0; }
