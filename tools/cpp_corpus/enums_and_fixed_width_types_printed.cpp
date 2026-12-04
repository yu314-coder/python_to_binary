// An enum and its enumerators print as ints, uint8_t as a character, and sizeof as a size_t.
#include <iostream>
#include <cstdint>
#include <cstddef>
enum Color { Red, Green = 5, Blue };
enum class Mode : int { A = 1, B = 2 };
int main() {
    Color c = Blue;
    std::size_t n = 7;
    std::uint8_t byte = 65;
    std::int64_t big = -5;
    std::uint16_t half = 300;
    std::cout << c << " " << Green << " " << n << " " << byte << " " << big << " " << half << " " << static_cast<int>(Mode::B) << "\n";
    std::cout << sizeof(int) << " " << 'a' + 1 << " " << (char)('a' + 1) << "\n";
    return 0;
}
