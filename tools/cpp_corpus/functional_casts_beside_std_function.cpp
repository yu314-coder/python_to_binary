// Functional casts nested and mixed with std::function, uint8_t and a negative double
#include <cstdio>
#include <functional>
#include <vector>
#include <cstdint>
int twice(int v) { return v * 2; }
int main() {
    std::function<int(int)> f = twice;
    std::function<bool(int, int)> less = [](int a, int b) { return a < b; };
    std::vector<int> v = {3, 4};
    int total = v[0] + v[1];
    double mean = double(total) / int(v.size());
    char c = char('a' + 2);
    uint8_t small = uint8_t(300 - 40);
    long big = long(int(double(7.9)));
    bool lt = 1 < int(2.5);
    printf("%g %c %d %ld %d %d %d %d\n", mean, c, small, big, (int)lt, f(4), (int)less(1, 2), int(-3.5));
    return 0;
}
