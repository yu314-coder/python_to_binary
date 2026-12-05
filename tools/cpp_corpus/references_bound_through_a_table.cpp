// Through a table: an object by reference, and numbers of other widths bound to `const double &` and `const long &`.
#include <iostream>
#include <string>
using namespace std;
struct Shape;
struct Visitor { virtual ~Visitor() {} virtual void visit(Shape &s) = 0; virtual double scale(const double &by, const long &n) const { return by * (double)n; } };
struct Shape { int sides; string name; };
struct Counter : Visitor { int total = 0; void visit(Shape &s) override { total += s.sides; s.sides = 0; } };
int main() {
    Counter c; Visitor &v = c; Shape a{3, "tri"}, b{4, "quad"}; Shape *pb = &b;
    v.visit(a); v.visit(*pb);
    int i = 3; float f = 1.5f; short sh = 2;
    cout << c.total << a.sides << b.sides << " " << v.scale(i, sh) << " " << v.scale(f, i) << " " << v.scale(2, 3) << " " << v.scale(i + 0.5, i * 2) << "\n";
    for (int k = 0; k < 2; ++k) cout << v.scale(k, k + 1) << " ";
    cout << "\n";
    return 0;
}
