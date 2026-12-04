// fixed, scientific, uppercase and defaultfloat at a precision set by setprecision and by precision(), and showpos on doubles.
#include <iostream>
#include <iomanip>
int main() {
    double v = 3.14159265358979, big = 12345678.9, tiny = 0.000012345;
    std::cout << v << " " << big << " " << tiny << "\n";
    std::cout << std::fixed << std::setprecision(2) << v << " " << big << " " << tiny << "\n";
    std::cout << std::scientific << v << " " << big << " " << tiny << "\n";
    std::cout << std::uppercase << v << std::nouppercase << " " << std::defaultfloat << std::setprecision(10) << v << "\n";
    std::cout << std::setprecision(0) << v << " " << std::fixed << v << " " << std::setprecision(6) << std::defaultfloat << 100.0 << "\n";
    std::cout << std::showpos << 1.5 << " " << -1.5 << " " << 0.0 << std::noshowpos << "\n";
    std::cout.precision(4);
    std::cout << v << " " << std::cout.precision() << "\n";
    return 0;
}
