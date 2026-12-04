// vector<int> v(n, 1); return v; - built in the caller's space, its const int & bound to a temporary.
#include <iostream>
#include <vector>
std::vector<int> make(int n) { std::vector<int> v(n, 1); v[0] = n; return v; }
int main() { std::cout << make(3).size() << " " << make(5)[0] << "\n"; return 0; }
