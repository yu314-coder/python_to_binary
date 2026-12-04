// A loop by value after a loop by reference over the same vector, each with its own x.
#include <iostream>
#include <vector>
int main() { std::vector<int> v(3, 4); for (int &x : v) x *= 2; for (int x : v) std::cout << x << ' '; std::cout << '\n'; return 0; }
