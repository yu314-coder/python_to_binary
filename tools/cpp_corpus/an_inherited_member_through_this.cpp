// `"[" + this->n + "]"` where `n` is a member of the base.
#include <iostream>
#include <string>
using namespace std;
struct B { string n = "bn"; };
struct D : B { string mine() const { return "[" + this->n + "]"; } }; int main() { D d; cout << d.mine() << "\n"; return 0; }
