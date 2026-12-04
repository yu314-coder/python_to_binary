// std::max and std::min over brace lists of ints, doubles and strings, beside max of two.
#include <cstdio>
#include <algorithm>
#include <string>
int main() { int a = 4, b = 9, c = 2; std::string x = "pear", y = "fig"; printf("%d %d %.1f %s %d\n", std::max({a, b, c}), std::min({a, b, c, 7}), std::max({1.5, 0.5}), std::min({x, y}).c_str(), std::max(a, b)); return 0; }
