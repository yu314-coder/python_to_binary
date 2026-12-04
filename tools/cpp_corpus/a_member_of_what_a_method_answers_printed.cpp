// A member of what a method answers, by value and through a pointer, printed
#include <iostream>
#include <string>
struct Point { double x; double y; };
struct Shape {
    Point corner;
    std::string label;
    Point at() const { return corner; }
    const Point *where() const { return &corner; }
    const std::string &name() const { return label; }
};
int main() {
    Shape s{{1.5, 2.25}, "box"};
    std::cout << s.at().x << " " << s.where()->y << " " << s.name()[1] << "\n";
    std::cout << s.at().x + s.where()->y << " " << s.name().size() << "\n";
    return 0;
}
