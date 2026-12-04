// std::tie in a sort's comparison, and assigned from make_pair
#include <iostream>
#include <tuple>
#include <vector>
#include <algorithm>
struct S { int a, b; };
int main() {
    std::vector<S> v = {{2, 1}, {1, 5}, {2, 0}, {1, 2}};
    std::sort(v.begin(), v.end(), [](const S &x, const S &y) { return std::tie(x.a, x.b) < std::tie(y.a, y.b); });
    for (auto &s : v) std::cout << s.a << s.b << " ";
    int q, r; std::tie(q, r) = std::make_pair(7 / 2, 7 % 2);
    std::cout << q << r << "\n";
    return 0;
}
