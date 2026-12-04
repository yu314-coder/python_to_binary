// A variable template with a value of another type, and one of a number
#include <iostream>
template <class T> constexpr int bits_v = sizeof(T) * 8;
template <int N> constexpr long square_v = (long)N * N;
template <class T> constexpr T half_v = T(1) / T(2);
int main() {
    std::cout << bits_v<char> << " " << bits_v<long long> << " " << square_v<3 + 4> << " " << half_v<double> << half_v<int> << "\n";
    return 0;
}
