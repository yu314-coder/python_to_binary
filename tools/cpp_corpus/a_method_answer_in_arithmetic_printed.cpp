// A method's answer used in arithmetic that changes its type, then printed
#include <iostream>
struct Counter {
    int n;
    int count() const { return n; }
};
int main() {
    Counter c{3};
    std::cout << c.count() * 2.5 << "\n";
    std::cout << c.count() / 2.0 << " " << c.count() + 0.25 << "\n";
    return 0;
}
