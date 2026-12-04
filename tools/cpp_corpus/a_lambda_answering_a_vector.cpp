// A lambda answering a vector, kept, sized, and indexed where it is called.
#include <iostream>
#include <vector>
int main() {
    auto make = [](int n) { std::vector<int> v(n, 1); v[0] = n; return v; };
    std::vector<int> got = make(4);
    std::cout << got.size() << " " << got[0] << " " << make(3).size() << " " << make(5)[0] << "\n";
    return 0;
}
