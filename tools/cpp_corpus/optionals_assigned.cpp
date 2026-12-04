// Optionals assigned values, other optionals and nullopt, of an int, a string and a struct.
#include <cstdio>
#include <optional>
#include <string>
struct Point { int x, y; };
int main() {
    std::optional<int> a = 5, b;
    b = a;
    a = std::nullopt;
    std::optional<std::string> s, t;
    s = std::string("hi");
    t = s;
    s = std::nullopt;
    std::optional<Point> p;
    Point q; q.x = 1; q.y = 2;
    p = q;
    printf("%d %d %d %d %s %d %d\n", (int)a.has_value(), (int)b.has_value(), *b, (int)s.has_value(), t->c_str(), p->x + p->y, (int)(p.has_value() && !a));
    return 0;
}
