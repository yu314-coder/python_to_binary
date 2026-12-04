// for (int &x : v) cin >> x fills the vector itself.
#include <iostream>
#include <vector>
int main() { std::vector<int> v(3); for (int &x : v) std::cin >> x; std::cout << v[0] + v[1] + v[2] << "\n"; return 0; }
