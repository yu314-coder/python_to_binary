// An assignment's right side is evaluated before its left: a memo filled by its own recursion, and an element given what grows its vector.
#include <cstdio>
#include <map>
#include <string>
#include <vector>
std::map<int, long long> memo;
std::vector<int> grow;
int add(int n) { for (int i = 0; i < n; i++) grow.push_back(i); return n; }
long long fib(int n) {
    if (n < 2) return n;
    auto it = memo.find(n); if (it != memo.end()) return it->second;
    return memo[n] = fib(n - 1) + fib(n - 2);
}
int main() {
    std::map<std::string, int> counts;
    counts["a"] += (int)fib(10);
    grow.push_back(7);
    grow[0] += add(50);
    int x = 3, y = 4;
    x = y + 1;
    std::vector<int> v(3);
    v[1] = x * 2;
    printf("%lld %zu %d %d %d %zu %d\n", fib(60), memo.size(), counts["a"], grow[0], v[1], grow.size(), x);
    return 0;
}
