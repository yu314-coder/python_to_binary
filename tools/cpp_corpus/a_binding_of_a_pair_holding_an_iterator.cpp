// A structured binding of a pair holding a list iterator, the iterator dereferenced
#include <cstdio>
#include <list>
#include <utility>
int main() {
    std::list<int> l = {4, 5};
    std::pair<std::list<int>::iterator, bool> p(l.begin(), true);
    auto [it, ok] = p;
    printf("%d %d\n", *it, (int)ok);
    return 0;
}
