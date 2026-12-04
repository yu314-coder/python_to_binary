// Two pairs of a string and an int declared together, compared
#include <cstdio>
#include <string>
#include <utility>
int main() { std::pair<std::string, int> a("b", 1), b("a", 9); printf("%d %d %d\n", a < b, a > b, a == a); return 0; }
