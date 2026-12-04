// A program's own is_same_v beside the library's
#include <iostream>
#include <type_traits>
template <class A, class B> constexpr bool is_same_v = sizeof(A) == sizeof(B);
int main() {
    std::cout << is_same_v<int, float> << std::is_same_v<int, float> << "\n";
    return 0;
}
