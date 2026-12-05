// Operators with a number on the left, each answering from a brace list, beside the members that take the number on the right.
#include <iostream>
using namespace std;
struct Vec2 {
    double x, y;
    Vec2 operator*(double k) const { return {x * k, y * k}; }
    Vec2 operator+(const Vec2 &o) const { return {x + o.x, y + o.y}; }
};
Vec2 operator*(double k, const Vec2 &v) { return v * k; }
Vec2 operator-(int k, const Vec2 &v) { return {k - v.x, k - v.y}; }
double dot(const Vec2 &a, const Vec2 &b) { return a.x * b.x + a.y * b.y; }
int main() {
    Vec2 a{1, 2}; double h = 0.5; int n = 3;
    Vec2 b = 2.0 * a;
    Vec2 c = h * a + b;
    Vec2 d = (h + 1) * a;
    Vec2 e = n - a;
    Vec2 f = a * 3.0 + 2 * b;
    double plain = h * 2.0 * n;
    cout << b.x << b.y << " " << c.x << c.y << " " << d.x << d.y << " " << e.x << e.y << " " << f.x << f.y << " " << plain << " " << dot(2.0 * a, b) << "\n";
    return 0;
}
