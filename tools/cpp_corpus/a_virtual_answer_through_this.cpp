// string n = this->name(); and string n = name(); mean the same call.
#include <cstdio>
#include <string>
using namespace std;
class Shape { public: virtual ~Shape() {} virtual string name() const { return "shape"; } 
  string full() const { string n = name(); return n + "!"; } string full2() const { string n = this->name(); return n; } };
class Rect : public Shape { public: string name() const override { return "rect"; } };
int main() { Shape *s = new Rect(); printf("%s %s\n", s->full().c_str(), s->full2().c_str()); delete s; return 0; }
