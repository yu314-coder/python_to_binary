// A multiset: counted, one of several equal elements erased, walked, lower_bound
#include <iostream>
#include <set>
int main() {
    std::multiset<int> m = {5, 1, 5, 3, 5};
    std::cout << m.size() << " " << m.count(5) << " ";
    m.erase(m.find(5));
    std::cout << m.count(5) << " ";
    for (int x : m) std::cout << x;
    std::cout << " " << *m.lower_bound(4) << "\n";
    return 0;
}
