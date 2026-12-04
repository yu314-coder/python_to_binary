// template arguments worked out from an expression: a comparison in parentheses, sizeof, arithmetic
#include <cstdio>
#include <type_traits>
template <bool B> struct Pick { static const int value = 1; };
template <> struct Pick<false> { static const int value = 2; };
template <int N> struct Size { int data[N]; };
int main() {
    std::conditional_t<(sizeof(int) > 2), long, short> a = 5;
    typename std::conditional<(sizeof(char) > 2), long, short>::type b = 6;
    Size<2 + 3> five;
    Size<sizeof(int) * 2> eight;
    printf("%d %d %d %d\n", (int)sizeof(a), (int)sizeof(b), (int)(sizeof(five) / sizeof(int)), (int)(sizeof(eight) / sizeof(int)));
    printf("%d %d %d\n", Pick<(1 > 2)>::value, Pick<(3 > 2)>::value, Pick<sizeof(long) == 8>::value);
    return 0;
}
