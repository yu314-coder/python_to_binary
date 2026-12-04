// numeric_limits of size_t, int64_t, uint8_t and int32_t is the copy for the type each names.
#include <iostream>
#include <limits>
#include <cstdint>
#include <cstddef>
int main() {
    std::cout << std::numeric_limits<std::size_t>::max() << " " << std::numeric_limits<std::int64_t>::min() << " "
              << (int)std::numeric_limits<std::uint8_t>::max() << " " << std::numeric_limits<std::int32_t>::max() << "\n";
    return 0;
}
