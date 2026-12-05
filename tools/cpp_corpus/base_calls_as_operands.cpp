// A base's method that answers an object: kept in a variable, added to a literal, asked for its size, through two levels of base.
#include <iostream>
#include <string>
using namespace std;
struct B { virtual ~B() {} virtual string name() const { return "base"; } virtual string pad(const string &s, int n) const { return s + string(n, '.'); } };
struct M : B { string name() const override { return "mid<" + B::name() + ">"; } };
struct D : M {
    string name() const override { string inner = M::name(); string far = B::name(); return inner + "/" + far; }
    string pad(const string &s, int n) const override { return "[" + B::pad(s, n) + "]" + B::pad("x", 1); }
    int len() const { return (int)M::name().size(); }
};
int main() { D d; B &b = d; cout << b.name() << " " << b.pad("ab", 2) << " " << d.len() << "\n"; return 0; }
