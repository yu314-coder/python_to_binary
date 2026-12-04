// Bitsets: set, tested, shifted, combined, converted, and the exceptions they throw
#include <bitset>
#include <iostream>
#include <stdexcept>
#include <string>
int main() {
    std::bitset<100> big;
    big[99] = 1; big[70] = true; big.set(3);
    std::cout << big.count() << " " << big.test(70) << " " << big[64] << " " << (big >> 30).count() << "\n";
    std::bitset<8> a("10110"), b(std::string("1111"));
    std::cout << a << " " << b << " " << (a & b) << " " << (a | b) << " " << (a ^ b) << " " << ~a << "\n";
    std::cout << (a << 2) << " " << (a >> 1) << " " << a.to_ulong() << " " << (a == b) << (a != b) << "\n";
    a.flip(0).reset(1);
    std::cout << a.to_string() << " " << a.to_string('.', '#') << " " << a.any() << a.none() << a.all() << " " << a.size() << "\n";
    try { std::bitset<4> bad("10x1"); } catch (const std::invalid_argument &e) { std::cout << "invalid: " << e.what() << "\n"; }
    try { a.test(9); } catch (const std::out_of_range &e) { std::cout << "range: " << e.what() << "\n"; }
    try { big.to_ulong(); } catch (const std::overflow_error &e) { std::cout << "overflow: " << e.what() << "\n"; }
    std::bitset<70> seventy(~0ULL);
    std::cout << seventy.count() << " " << std::bitset<12>(1234) << "\n";
    return 0;
}
