// emplace_back and emplace_front on a list and on deques, built where they live
#include <cstdio>
#include <deque>
#include <list>
#include <string>
struct Q { int k; Q(int a, int b) : k(a * 10 + b) { printf("built %d\n", k); } ~Q() { printf("gone %d\n", k); } };
int main() {
    std::list<Q> l;
    l.emplace_back(1, 2); l.emplace_front(3, 4);
    std::deque<Q> d;
    d.emplace_back(5, 6); d.emplace_front(7, 8);
    std::deque<std::string> ds; ds.emplace_back(2, 'q'); ds.emplace_front("front");
    printf("%d %d | %d %d | %s %s\n", l.front().k, l.back().k, d.front().k, d.back().k, ds.front().c_str(), ds.back().c_str());
    return 0;
}
