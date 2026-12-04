// push_back on vectors and a deque of other element types converts each argument
#include <cstdio>
#include <vector>
#include <deque>
int main() {
    std::vector<long long> big;
    std::vector<double> d;
    std::deque<short> s;
    int i = 300000; char c = 'A'; float f = 1.5f; long long w = 5000000000LL;
    big.push_back(i); big.push_back(c); d.push_back(i); d.push_back(f); s.push_back(i % 7); big.push_back(w);
    std::vector<int> same; same.push_back(i);
    printf("%lld %lld %g %g %d %lld %d %zu\n", big[0], big[1], d[0], d[1], s[0], big[2], same[0], big.size());
    return 0;
}
