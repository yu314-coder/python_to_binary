// cout << n.label() on a reference, a pointer and a parameter, where label() is virtual and answers a string.
#include <iostream>
#include <string>
using namespace std;
class Named { public: virtual string label() const { return "named"; } virtual ~Named() {} };
class Both : public Named { public: string label() const override { return "both"; } };
void show(const Named &n) { cout << n.label() << "|" << n.label().size() << "\n"; }
int main() { Both b; Named &n = b; Named *p = &b; cout << n.label() << " " << p->label() << "\n"; show(b);
  string s = "<" + n.label() + ">"; cout << s << (n.label() == "both") << "\n"; return 0; }
