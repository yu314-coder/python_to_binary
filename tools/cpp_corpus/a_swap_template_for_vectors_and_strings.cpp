// A swap template of the program's own, used on vectors and on strings
#include <cstdio>
#include <vector>
#include <string>
template<typename T> void myswap(T &a, T &b) { T held = a; a = b; b = held; }
int main() { std::vector<int> x(2, 1), y(3, 2); myswap(x, y); std::string p = "left", q = "right"; myswap(p, q); printf("%zu %zu %s %s\n", x.size(), y.size(), p.c_str(), q.c_str()); return 0; }
