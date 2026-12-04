// An auto answer of a long long, stored and printed with printf
#include <cstdio>
auto big(int a) { return (long long)a << 40; }
int main() { long long v = big(3); printf("%lld\n", v); return 0; }
