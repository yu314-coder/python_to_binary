// A variable template a program defines from a trait, read in if constexpr
#include <iostream>
#include <type_traits>
template <class T> inline constexpr bool integral_v = std::is_integral<T>::value;
template <typename T> T scaled(T v) {
    if constexpr (integral_v<T>) return v * 10;
    else return v / 2;
}
int main() { std::cout << scaled(4) << " " << scaled(5.0) << " " << integral_v<char> << integral_v<float> << "\n"; return 0; }
