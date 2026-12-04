// setf with a field mask, unsetf, and flags() saved and restored through ios_base::fmtflags.
#include <iostream>
int main() {
    std::cout.setf(std::ios::fixed, std::ios::floatfield);
    std::cout.precision(3);
    std::cout << 2.0 << "\n";
    std::cout.unsetf(std::ios::floatfield);
    std::cout << 2.0 << "\n";
    std::ios_base::fmtflags saved = std::cout.flags();
    std::cout.setf(std::ios::hex, std::ios::basefield);
    std::cout << 255 << "\n";
    std::cout.flags(saved);
    std::cout << 255 << "\n";
    return 0;
}
