// (Rect *)&sh where sh is a reference: the address of what it names.
#include <iostream>
using namespace std;
struct Shape { int id = 1; virtual ~Shape() {} virtual int area() const { return 1; } };
struct Rect : Shape { int w = 5; int area() const override { return w; } int width() const { return w; } };
int main() {
    Rect r;
    Shape &sh = r;
    Shape *q = &sh;
    cout << q->area() << "\n";
    Rect *d = (Rect *)&sh;
    cout << d->w << "\n";
    Rect *e = (Rect *)(&sh);
    cout << e->width() << "\n";
    const Shape *c = (const Shape *)&sh;
    cout << c->id << "\n";
    int n = 7; int &m = n; long *lp = (long *)&m; int *ip = (int *)&m;
    cout << *ip << (lp != nullptr) << "\n";
}
