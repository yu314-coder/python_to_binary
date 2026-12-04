// GCC's bit builtins at every width: popcount, clz, ctz, parity, ffs, bswap, expect
#include <cstdio>
int main() {
    unsigned long long v = 0xF0F0000000000000ULL;
    int x = 40;
    if (__builtin_expect(x > 3, 1)) x++;
    printf("%d %d %d %d %d %d %d\n", __builtin_popcountll(v), __builtin_clzll(v), __builtin_ctzll(v), __builtin_parity(7u), __builtin_ffs(x), __builtin_clz(1u), __builtin_ctz(8u));
    printf("%x %llx %d\n", __builtin_bswap32(0x12345678u), __builtin_bswap64(0x0102030405060708ULL), __builtin_popcountl(255ul));
    return 0;
}
