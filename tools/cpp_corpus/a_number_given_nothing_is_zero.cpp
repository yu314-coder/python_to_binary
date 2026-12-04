// int(), double(), char() and T() written out for numbers: each is zero.
#include <cstdio>
#include <cstdint>
template <typename T> T zero() { return T(); }
int main() { int a = int(); double d = double(); unsigned char c = (unsigned char)(char() + 1); uint8_t u = uint8_t(); printf("%d %g %d %d %d %g %d\n", a, d, (int)c, (int)u, zero<int>(), zero<double>(), (int)zero<bool>()); return 0; }
