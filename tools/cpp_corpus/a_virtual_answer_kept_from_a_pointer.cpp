// string a = s->name(); through a base pointer answers the derived class's string.
#include <cstdio>
#include <string>
using namespace std;
class Shape { public: virtual ~Shape() {} virtual string name() const { return "shape"; } };
class Rect : public Shape { public: Rect() {} string name() const override { return "rect"; } };
string outside(const Shape &s) { string n = s.name(); return n; }
int main() { Shape *s = new Rect(); string a = s->name(); printf("%s %s\n", a.c_str(), outside(*s).c_str()); delete s; return 0; }
