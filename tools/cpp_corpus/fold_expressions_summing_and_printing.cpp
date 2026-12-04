// A fold summing a pack in an auto function, and one printing a pack through commas
#include <iostream>
template <typename... T> auto sum(T... xs) { return (xs + ... + 0); }
template <typename... T> void print_all(const T &...xs) { ((std::cout << xs << ' '), ...); std::cout << '\n'; }
int main() { std::cout << sum(1, 2, 3, 4) << "\n"; print_all(1, "two", 3.5); return 0; }
