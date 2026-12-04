// A deque of strings and of a counted class, pushed and popped at both ends.
#include <cstdio>
#include <deque>
#include <string>
static int live = 0;
struct T { int v; T() : v(0) { live++; } T(int x) : v(x) { live++; } T(const T &o) : v(o.v) { live++; } T &operator=(const T &o) { v = o.v; return *this; } ~T() { live--; } };
int main() {
    {
        std::deque<std::string> d;
        for (int i = 0; i < 20; ++i) { d.push_back(std::string(i % 5 + 1, 'a' + i % 26)); d.push_front("f" + std::to_string(i)); }
        d.pop_front(); d.pop_back();
        printf("%lu %s %s %s\n", d.size(), d.front().c_str(), d.back().c_str(), d[7].c_str());
        std::deque<T> q;
        for (int i = 0; i < 30; ++i) { q.push_back(T(i)); }
        for (int i = 0; i < 10; ++i) { q.pop_front(); }
        printf("%d %d %lu\n", q.front().v, q.back().v, q.size());
    }
    printf("live %d\n", live);
    return 0;
}
