// Left, right and binary folds over +, &&, ||, the comma and <<
#include <cstdio>
#include <iostream>
#include <string>
template <typename... T> auto total(T... xs) { return (... + xs); }
template <typename... T> bool all_positive(T... xs) { return ((xs > 0) && ...); }
template <typename... T> bool any_zero(T... xs) { return (... || (xs == 0)); }
template <typename... T> int count_args(const T &...xs) { return (0 + ... + (xs, 1)); }
template <typename... T> void show(const T &...xs) { (std::cout << ... << xs) << "\n"; }
template <typename... T> long minus_left(T... xs) { return (1000 - ... - xs); }
int main() {
    std::cout << total(1, 2, 3) << " " << total(1.5, 2.5) << " " << all_positive(1, 2, 3) << all_positive(1, -2) << " " << any_zero(3, 0, 1) << any_zero(1) << "\n";
    std::cout << count_args(1, "a", 2.0, 'c') << " " << minus_left(10, 20, 30) << "\n";
    show(1, " and ", 2.5, std::string(" and "), 'z');
    return 0;
}
