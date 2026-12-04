// auto answers through templates, a pack, if constexpr and a class template's methods
#include <iostream>
#include <type_traits>
template <typename T> auto twice(T a) { return a + a; }
template <typename... T> auto total(T... xs) { return (xs + ... + 0); }
template <typename T> auto describe(T v) {
    if constexpr (std::is_integral_v<T>) return v * 10;
    else return v / 2;
}
template <typename T> struct Box {
    T v;
    auto get() const { return v; }
    auto doubled() const { return twice(v); }
};
int main() {
    Box<double> b{1.25};
    std::cout << twice(3) << " " << twice(1.25) << " " << total(1, 2, 3) << " " << total(1.5, 2) << "\n";
    std::cout << describe(4) << " " << describe(5.0) << " " << b.get() << " " << b.doubled() << "\n";
    auto t = total(4, 5);
    std::cout << t << "\n";
    return 0;
}
