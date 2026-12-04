// A reference to a list iterator, dereferenced through the reference
#include <cstdio>
#include <list>
int main() {
    std::list<int> l = {4, 5};
    auto it = l.begin();
    auto &ref = it;
    printf("%d %d\n", *ref, *it);
    return 0;
}
