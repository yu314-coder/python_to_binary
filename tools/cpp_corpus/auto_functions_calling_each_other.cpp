// auto functions calling each other, one declared before it is defined, and an operator
#include <iostream>
auto square(double x) { return x * x; }
auto hyp(double a, double b) { return square(a) + square(b); }
auto later(int);
auto later(int a) { return a * 3; }
struct V { int x, y; };
auto operator+(const V &a, const V &b) { return V{a.x + b.x, a.y + b.y}; }
int main() {
    V s = V{1, 2} + V{3, 4};
    std::cout << hyp(3, 4) << " " << later(5) << " " << s.x << s.y << "\n";
    return 0;
}
