// accumulate, adjacent_difference, partial_sum, inner_product, iota, gcd and lcm
#include <cstdio>
#include <list>
#include <numeric>
#include <string>
#include <vector>
int main() {
    std::vector<int> v = {3, 1, 4, 1, 5};
    std::list<double> l = {0.5, 1.5, 2.0};
    long long big = std::accumulate(v.begin(), v.end(), 10000000000LL);
    double lsum = std::accumulate(l.begin(), l.end(), 0.0);
    int prod = std::accumulate(v.begin(), v.end(), 1, [](int a, int b) { return a * b; });
    std::vector<int> d(5), ps(5);
    std::adjacent_difference(v.begin(), v.end(), d.begin());
    std::partial_sum(v.begin(), v.end(), ps.begin(), [](int a, int b) { return a > b ? a : b; });
    int dot = std::inner_product(v.begin(), v.end(), ps.begin(), 0);
    std::vector<char> letters(4); std::iota(letters.begin(), letters.end(), 'w');
    printf("%lld %g %d %d %d %d %d %c%c %d %d %d\n", big, lsum, prod, d[1], d[4], ps[2], dot, letters[0], letters[3], std::gcd(84, -36), std::lcm(4, 6), std::reduce(v.begin(), v.end(), 0));
    return 0;
}
