// A lambda that calls itself through the std::function it is stored in
#include <cstdio>
#include <functional>
int main() {
    std::function<int(int)> fact = [&](int n) { return n < 2 ? 1 : n * fact(n - 1); };
    printf("%d\n", fact(6));
    return 0;
}
