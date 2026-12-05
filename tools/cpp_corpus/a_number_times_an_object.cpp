// `2.0 * a` - an operator whose left operand is a number is a function, and the use of it a call.
#include <iostream>
using namespace std;
struct Vec2 { double x, y; Vec2 operator*(double k) const { return {x * k, y * k}; } };
Vec2 operator*(double k, const Vec2 &v) { return v * k; }
Vec2 operator+(const Vec2 &a, const Vec2 &b) { return {a.x + b.x, a.y + b.y}; }
int main() {
    Vec2 a{1, 2};
    Vec2 b = 2.0 * a;
    Vec2 c = a * 3.0 + b;
    cout << b.x << b.y << " " << c.x << c.y << "\n";
    return 0;
}
