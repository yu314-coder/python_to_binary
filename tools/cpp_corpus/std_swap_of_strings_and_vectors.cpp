// std::swap on two strings and on two vectors
#include <cstdio>
#include <vector>
#include <string>
int main() { std::string a = "left", b = "right"; std::swap(a, b); std::vector<int> x(2, 1), y(3, 2); std::swap(x, y); printf("%s %s %zu %zu\n", a.c_str(), b.c_str(), x.size(), y.size()); return 0; }
