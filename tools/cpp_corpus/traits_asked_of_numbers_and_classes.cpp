// is_arithmetic, is_scalar, is_fundamental, remove_cv and decay asked of numbers, pointers and a string.
#include <cstdio>
#include <type_traits>
#include <string>
template <typename T> const char *kind() { return std::is_arithmetic<T>::value ? "number" : "other"; }
template <typename T> int scalar() { return std::is_scalar<T>::value; }
int main() {
    printf("%s %s %s %s %d %d %d %d %d\n", kind<int>(), kind<double>(), kind<std::string>(), kind<unsigned char>(),
        (int)std::is_integral<char>::value, (int)std::is_floating_point<int>::value, scalar<int *>(), scalar<std::string>(), (int)std::is_fundamental<void>::value);
    std::remove_cv<const int>::type x = 4;
    std::decay<const int &>::type y = 5;
    x += 1; y += 1;
    printf("%d %d %d\n", x, y, (int)std::is_same<std::decay<const long &>::type, long>::value);
    return 0;
}
