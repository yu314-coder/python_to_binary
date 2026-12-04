// A list walked backwards, changed through the walk, and its base
#include <cstdio>
#include <list>
int main() {
    std::list<int> l = {7, 8, 9};
    for (auto it = l.rbegin(); it != l.rend(); ++it) { *it += 1; printf("%d ", *it); }
    std::list<int>::reverse_iterator r = l.rbegin();
    ++r;
    printf("| %d %d %zu\n", *r, *r.base(), l.size());
    return 0;
}
