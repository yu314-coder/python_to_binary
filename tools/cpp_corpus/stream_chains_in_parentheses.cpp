// A stream chain in parentheses, continued after them
#include <iostream>
int main() {
    int a = 1; double b = 2.5;
    (std::cout << a << " " << b) << "\n";
    ((std::cout << a) << b) << "\n";
    return 0;
}
