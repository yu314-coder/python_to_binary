// true and false keep their type: an overload, auto, make_pair, printf and a list
#include <cstdio>
#include <iostream>
#include <utility>
#include <vector>
void show(int) { std::cout << "int "; }
void show(bool) { std::cout << "bool "; }
auto yes() { return true; }
int main() {
    show(true); show(1); show(false);
    auto b = true;
    show(b); show(yes());
    auto p = std::make_pair(true, 2);
    std::cout << sizeof(p.first) << sizeof(b) << " ";
    printf("%d %d ", true, false);
    std::vector<bool> v = {true, false, true};
    int on = 0; for (bool x : v) on += x;
    std::cout << on << "\n";
    if constexpr (true) std::cout << "always\n";
    while (true) { break; }
    return 0;
}
