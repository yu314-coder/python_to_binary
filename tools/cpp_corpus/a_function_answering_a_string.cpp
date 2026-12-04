// std::function<std::string(int)> called, and its answer sized.
#include <iostream>
#include <functional>
#include <string>
int main() {
    std::function<std::string(int)> f = [](int n) { return std::string(n, '*'); };
    std::cout << f(3) << " " << f(2).size() << "\n";
    std::function<int(int, int)> add = [](int a, int b) { return a + b; };
    std::cout << add(2, 3) << "\n";
    return 0;
}
