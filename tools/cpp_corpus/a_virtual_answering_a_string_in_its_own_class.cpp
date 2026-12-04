// return name() + "!"; inside the class: the call goes through the table and its answer needs room.
#include <cstdio>
#include <string>
using namespace std;
class Shape { public: virtual ~Shape() {} virtual string name() const { return "shape"; }
  string full() const { return name() + "!"; } };
class Rect : public Shape { public: string name() const override { return "rect"; } };
string outside(const Shape &s) { return s.name() + "?"; }
int main() { Shape *s = new Rect(); printf("%s %s\n", s->full().c_str(), outside(*s).c_str()); delete s; return 0; }
