// Recursive functions answering auto: the first return settles the type
#include <iostream>
auto fact(int n) { if (n <= 1) return 1LL; return n * fact(n - 1); }
auto fib(int n) { if (n < 2) return n; return fib(n - 1) + fib(n - 2); }
int main() { std::cout << fact(20) << " " << fib(20) << "\n"; return 0; }
