// A std::function declared first and assigned a lambda that calls it
#include <cstdio>
#include <functional>
int main() {
    std::function<long long(int)> fib;
    fib = [&](int n) -> long long { return n < 2 ? n : fib(n - 1) + fib(n - 2); };
    printf("%lld\n", fib(30));
    return 0;
}
