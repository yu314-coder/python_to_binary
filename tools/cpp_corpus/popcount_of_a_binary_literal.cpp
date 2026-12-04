// __builtin_popcount and its kin on a binary literal, printed through a stream
#include <iostream>
int main() {
    unsigned x = 0b10110110u;
    std::cout << __builtin_popcount(x) << " " << __builtin_ctz(x) << " " << __builtin_clz(x) << " " << __builtin_popcountll(0xFFFFFFFFFFULL) << "\n";
    return 0;
}
