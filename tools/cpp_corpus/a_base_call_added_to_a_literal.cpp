// `"square(" + Rect::name() + ")"` - the base's own method, named, answers an object and is an operand.
#include <iostream>
#include <string>
using namespace std;
struct Shape { virtual ~Shape() {} virtual string name() const { return "shape"; } };
struct Rect : Shape { string name() const override { return "rect"; } };
struct Square : Rect { string name() const override { return "square(" + Rect::name() + ")"; } };
int main() {
    Square s; Shape &r = s;
    cout << r.name() << "\n";
    return 0;
}
