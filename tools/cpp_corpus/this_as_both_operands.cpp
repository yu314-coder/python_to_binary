// *this + *this, *this + o and *this == o inside a class's own methods.
#include <iostream>
#include <string>
struct V {
    int x, y;
    V(int a, int b) : x(a), y(b) {}
    V operator+(const V &o) const { return V(x + o.x, y + o.y); }
    V &operator+=(const V &o) { *this = *this + o; return *this; }
    V twice() const { return *this + *this; }
    bool operator==(const V &o) const { return x == o.x && y == o.y; }
    bool same(const V &o) const { return *this == o; }
};
int main() { V a(1, 2); a += V(3, 4); V t = a.twice(); std::cout << a.x << a.y << " " << t.x << t.y << " " << a.same(V(4, 6)) << "\n"; return 0; }
