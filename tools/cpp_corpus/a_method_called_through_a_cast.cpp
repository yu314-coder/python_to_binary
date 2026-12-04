// static_cast<Rect &>(sh).name() and static_cast<Rect *>(p)->name(): the cast is given a name and the call made on it.
#include <iostream>
#include <string>
using namespace std;
struct Shape { virtual ~Shape() {} virtual double area() const = 0; };
struct Rect : Shape { double w, h; Rect(double a, double b) : w(a), h(b) {} double area() const override { return w * h; } string name() const { return "rect"; } };
int main() {
    Rect r(2, 3);
    Shape &sh = r;
    cout << sh.area() << " " << static_cast<Rect &>(sh).name() << "\n";
    Shape *p = &r;
    cout << static_cast<Rect *>(p)->name() << "\n";
    if (Rect *q = dynamic_cast<Rect *>(p)) cout << q->w << " " << static_cast<const Rect &>(sh).area() << "\n";
    string kept = static_cast<Rect *>(p)->name();
    cout << kept << kept.size() << "\n";
}
