// iota, accumulate into a long long and into a string, partial_sum and gcd
#include <iostream>
#include <numeric>
#include <vector>
#include <string>
int main() {
    std::vector<int> v(5); std::iota(v.begin(), v.end(), 1);
    long long p = std::accumulate(v.begin(), v.end(), 1LL, [](long long a, int b) { return a * b; });
    std::string joined = std::accumulate(v.begin() + 1, v.end(), std::to_string(v[0]), [](std::string a, int b) { return a + "-" + std::to_string(b); });
    std::vector<int> ps(5); std::partial_sum(v.begin(), v.end(), ps.begin());
    std::cout << p << " " << joined << " " << ps[4] << " " << std::gcd(12, 18) << "\n";
    return 0;
}
