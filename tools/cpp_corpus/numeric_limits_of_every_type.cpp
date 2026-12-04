// numeric_limits digits, signedness and extremes for every arithmetic type, and for a class it has no copy for.
#include <cstdio>
#include <limits>
#include <cmath>
template <typename T> void show(const char *name) {
    printf("%s %d %d %d %d %d\n", name, std::numeric_limits<T>::digits, std::numeric_limits<T>::digits10, (int)std::numeric_limits<T>::is_signed, (int)std::numeric_limits<T>::is_integer, (int)std::numeric_limits<T>::is_specialized);
}
struct Thing { int x; };
int main() {
    show<bool>("bool"); show<char>("char"); show<signed char>("schar"); show<unsigned char>("uchar"); show<short>("short"); show<unsigned short>("ushort");
    show<int>("int"); show<unsigned>("uint"); show<long>("long"); show<unsigned long>("ulong"); show<long long>("llong"); show<unsigned long long>("ullong");
    show<float>("float"); show<double>("double"); show<Thing>("thing");
    printf("%d %d %ld %lu %lld %llu\n", (int)std::numeric_limits<short>::min(), (int)std::numeric_limits<unsigned char>::max(), std::numeric_limits<long>::max(), std::numeric_limits<unsigned long>::max(), std::numeric_limits<long long>::min(), std::numeric_limits<unsigned long long>::max());
    printf("%g %g %g %g %g\n", std::numeric_limits<float>::min(), std::numeric_limits<float>::max(), std::numeric_limits<float>::epsilon(), std::numeric_limits<double>::denorm_min(), std::numeric_limits<double>::lowest());
    double inf = std::numeric_limits<double>::infinity(), nan = std::numeric_limits<double>::quiet_NaN();
    printf("%g %g %d %d %d %d\n", inf, -inf, (int)std::isnan(nan), (int)(nan != nan), std::numeric_limits<float>::max_exponent, std::numeric_limits<double>::min_exponent10);
    int smallest = std::numeric_limits<int>::max();
    int xs[] = {5, 3, 9};
    for (int x : xs) { if (x < smallest) { smallest = x; } }
    printf("%d %f\n", smallest, std::numeric_limits<float>::infinity());
    return 0;
}
