// A program's own struct named pair, while std's pair is in the headers
#include <cstdio>
#include <vector>
struct pair { int a, b; };
int main() { pair p{1, 2}; std::vector<int> v(2, 7); printf("%d %d %d\n", p.a, p.b, v[1]); return 0; }
