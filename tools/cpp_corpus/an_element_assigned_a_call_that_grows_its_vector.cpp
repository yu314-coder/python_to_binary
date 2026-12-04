// grow[0] = push(100): the call grows the vector before the element is reached
#include <cstdio>
#include <vector>
std::vector<long long> grow;
long long push(int n) { for (int i = 0; i < n; i++) grow.push_back(i); return n; }
int main() { grow.push_back(0); grow[0] = push(100); printf("%lld %zu\n", grow[0], grow.size()); return 0; }
