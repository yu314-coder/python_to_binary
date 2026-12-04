// Named &n = b; cout << n.label(): a reference the body declares is an object the stream can ask.
#include <iostream>
#include <string>
using namespace std;
class Named { public: virtual string label() const { return "named"; } virtual ~Named() {} int n = 3; string plain() const { return "p"; } };
class Both : public Named { public: string label() const override { return "both"; } };
int main() { Both b; Named &n = b; cout << n.label() << n.plain() << "\n"; const Named &c = b; cout << c.label().size() << "\n"; return 0; }
