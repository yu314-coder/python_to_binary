// A struct of numbers with values of its own, declared without a list
#include <iostream>
struct P { int a; int b = 5; double c = 1.5; int d; };
int main() {
    P e;
    e.a = 0; e.d = 0;
    std::cout << e.b << " " << e.c << "\n";
    P f{};
    std::cout << f.a << f.b << " " << f.c << f.d << "\n";
    return 0;
}
