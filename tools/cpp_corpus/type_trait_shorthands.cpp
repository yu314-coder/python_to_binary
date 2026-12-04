// The trait shorthands: _v in if constexpr and printed, _t as types
#include <iostream>
#include <type_traits>
#include <string>
template <typename T> std::string kind(T) {
    if constexpr (std::is_same_v<T, bool>) return "bool";
    else if constexpr (std::is_integral_v<T>) return std::is_signed_v<T> ? "signed" : "unsigned";
    else if constexpr (std::is_floating_point_v<T>) return "floating";
    else if constexpr (std::is_pointer_v<T>) return "pointer";
    else return "other";
}
int main() {
    int i = 0; unsigned u = 0; double d = 0; const char *p = "x";
    std::cout << kind(i) << " " << kind(u) << " " << kind(d) << " " << kind(p) << " " << kind(true) << "\n";
    std::remove_reference_t<int &> a = 3;
    std::conditional_t<true, long, short> b = 40;
    std::decay_t<const int &> c = 5;
    std::cout << a << " " << b << " " << c << " " << std::is_same_v<std::remove_cv_t<const int>, int> << std::is_arithmetic_v<std::string> << "\n";
    return 0;
}
