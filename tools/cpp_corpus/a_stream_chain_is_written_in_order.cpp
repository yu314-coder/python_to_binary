// C++17 writes `os << a << f()` left to right: what is to the left is written before f() runs, through cout, a string stream and an inserter of the program's own.
#include <iostream>
#include <sstream>
#include <string>
struct V {
    int v;
    V(int a) : v(a) {}
};
std::ostream &operator<<(std::ostream &os, const V &p) { return os << "V" << p.v; }
int f() { std::cout << "[f]"; return 7; }
std::string label(int i) { std::cout << "[label " << i << "]"; return "L" + std::to_string(i); }
struct Item {
    int id;
    std::string name() const { std::cout << "[name]"; return "item" + std::to_string(id); }
};
std::ostream &operator<<(std::ostream &os, const Item &it) { return os << "(" << it.name() << ")"; }
int main() {
    std::cout << "a" << V(f()) << "\n";
    std::cout << "b" << label(1) << "c" << label(2) << "\n";
    std::ostringstream ss;
    ss << "s" << label(3) << "t" << label(4);
    std::cout << "\n" << ss.str() << "\n";
    Item it{7};
    std::cout << "x" << it << "y" << label(5) << "\n";
    return 0;
}
