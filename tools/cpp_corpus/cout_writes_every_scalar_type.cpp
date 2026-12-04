// Every scalar type C++ gives the stream a form for: bool (and boolalpha), short, unsigned short, long long, unsigned long long, float, signed and unsigned char.
#include <iostream>
int main() {
    bool b = true, c = false;
    short s = -3; unsigned short us = 65535;
    long long ll = -1234567890123LL; unsigned long long ull = 18446744073709551615ULL;
    float f = 1.5f; double d = 2.25;
    signed char sc = 'A'; unsigned char uc = 'B'; char ch = 'C';
    std::cout << b << c << " " << s << " " << us << " " << ll << " " << ull << "\n";
    std::cout << f << " " << d << " " << sc << uc << ch << " " << 1e100 << " " << -0.0 << " " << 0.1f << "\n";
    std::cout << std::boolalpha << b << " " << c << " " << (3 > 2) << std::noboolalpha << " " << b << "\n";
    return 0;
}
