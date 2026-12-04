// A vector of `long long` copied and assigned: the element type is two words, and has no destructor to run.
#include <cstdio>
#include <vector>
long long fib(int n, std::vector<long long> &memo) {
    if (n < 2) return n;
    if (memo[n] != -1) return memo[n];
    memo[n] = fib(n - 1, memo) + fib(n - 2, memo);
    return memo[n];
}
int main() {
    std::vector<long long> memo(91, -1);
    long long big = fib(90, memo);
    std::vector<long long> copy = memo;
    std::vector<unsigned long long> other(3, 7);
    copy = memo;
    printf("%lld %lld %llu\n", big, copy[89], other[2]);
    return 0;
}
