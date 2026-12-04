// new vector<int>(3, 7) and new W(9) where the constructor takes a const int &.
#include <iostream>
#include <vector>
#include <string>
struct W { int v; W(const int &a) : v(a) {} };
int main() {
    std::vector<int> *p = new std::vector<int>(3, 7);
    W *w = new W(9);
    std::cout << p->size() << " " << (*p)[2] << " " << w->v << "\n";
    delete p; delete w;
    return 0;
}
