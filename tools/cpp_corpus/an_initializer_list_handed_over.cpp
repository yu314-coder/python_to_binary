// A function and a constructor taking std::initializer_list, and a vector from a brace list.
#include <cstdio>
#include <initializer_list>
#include <vector>
static int total(std::initializer_list<int> xs) { int s = 0; for (int x : xs) { s += x; } return s; }
struct Bag { std::vector<int> v; Bag(std::initializer_list<int> xs) { for (int x : xs) { v.push_back(x * 2); } } };
int main() {
    Bag b = {1, 2, 3};
    std::vector<int> w = {4, 5};
    printf("%d %lu %d %lu\n", total({1, 2, 3, 4}), b.v.size(), b.v[2], w.size());
    return 0;
}
