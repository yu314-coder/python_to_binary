// numeric_limits max, min, epsilon and infinity for int, unsigned, long long, char, float and double.
#include <cstdio>
#include <limits>
int main() {
    printf("%d %d %u %lld %d\n", std::numeric_limits<int>::max(), std::numeric_limits<int>::min(), std::numeric_limits<unsigned>::max(), std::numeric_limits<long long>::max(), (int)std::numeric_limits<char>::max());
    printf("%g %d %d\n", std::numeric_limits<double>::epsilon(), (int)(std::numeric_limits<double>::infinity() > 1e308), std::numeric_limits<int>::digits);
    printf("%g %g\n", std::numeric_limits<float>::max(), std::numeric_limits<double>::lowest());
    return 0;
}
