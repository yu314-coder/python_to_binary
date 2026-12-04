// hex, oct and dec - signed values as their type's bits - with showbase, uppercase and showpos as libc++ applies them.
#include <iostream>
#include <iomanip>
int main() {
    int n = 255, m = -1; long l = -2; unsigned u = 4000000000u;
    std::cout << std::hex << n << " " << m << " " << l << " " << u << std::dec << " " << n << "\n";
    std::cout << std::oct << n << " " << 0 << std::dec << "\n";
    std::cout << std::showbase << std::hex << n << " " << 0 << " " << std::oct << n << " " << 0 << std::dec << " " << n << std::noshowbase << "\n";
    std::cout << std::uppercase << std::showbase << std::hex << 48879 << std::nouppercase << std::noshowbase << std::dec << "\n";
    std::cout << std::showpos << 5 << " " << -5 << " " << 0 << " " << 5u << std::noshowpos << "\n";
    short sh = -1;
    std::cout << std::hex << sh << " " << (long long)-1 << std::dec << "\n";
    return 0;
}
