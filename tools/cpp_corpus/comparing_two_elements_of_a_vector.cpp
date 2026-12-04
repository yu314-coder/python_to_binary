// v[0] < v[1] and v[1] == v[1] on a vector of strings: the element's operators.
#include <cstdio>
#include <vector>
#include <string>
int main() { std::vector<std::string> v = {"a", "b"}; if (v[0] < v[1]) printf("lt "); printf("%d %d\n", v[0] < v[1], v[1] == v[1]); return 0; }
