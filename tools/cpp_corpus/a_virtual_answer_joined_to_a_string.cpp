// name() + " area=" + to_string((int)area()) in the base, called through a pointer.
#include <iostream>
#include <string>
using namespace std;
class Shape { public: virtual ~Shape() {} virtual double area() const = 0; virtual string name() const { return "shape"; }
  string full() const { return name() + " area=" + to_string((int)area()); } };
class Rect : public Shape { double w, h; public: Rect(double w, double h) : w(w), h(h) {} double area() const override { return w * h; } string name() const override { return "rect"; } };
int main() { Shape *s = new Rect(2, 3); cout << s->full() << "\n"; Rect *r = dynamic_cast<Rect *>(s);
  cout << (r != nullptr) << " " << s->area() << "\n"; delete s; return 0; }
