// A memoised Fibonacci: a recursive lambda in a std::function, a map as the memo
#include <iostream>
#include <functional>
#include <map>
int main() {
    std::map<int, long long> memo;
    std::function<long long(int)> fib = [&](int n) -> long long {
        if (n < 2) return n;
        auto it = memo.find(n); if (it != memo.end()) return it->second;
        return memo[n] = fib(n - 1) + fib(n - 2);
    };
    std::cout << fib(50) << "\n";
    return 0;
}
