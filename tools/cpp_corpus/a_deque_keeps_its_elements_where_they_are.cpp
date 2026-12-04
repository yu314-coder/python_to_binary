// A deque builds each element where it stays: a reference to the front outlives 300 pushes; copies and assignment as libc++ makes them.
#include <cstdio>
#include <deque>
#include <string>
struct T {
    int v;
    T(int x) : v(x) { printf("make %d\n", v); }
    T(const T &o) : v(o.v) { printf("copy %d\n", v); }
    T &operator=(const T &o) { printf("assign %d<-%d\n", v, o.v); v = o.v; return *this; }
    ~T() { printf("drop %d\n", v); }
};
int main() {
    {
        std::deque<T> d;
        d.push_back(T(1));
        d.push_front(T(2));
        T &first = d.front();
        for (int i = 3; i < 300; ++i) { d.push_back(T(i)); if (i % 100 == 0) { printf("still %d\n", first.v); } }
        while (d.size() > 3) { d.pop_back(); }
        d.pop_front();
        std::deque<T> e(d);
        std::deque<T> f;
        f.push_back(T(50));
        f = d;
        printf("%lu %d %d %lu\n", d.size(), d[0].v, d.back().v, f.size());
    }
    std::deque<std::string> s;
    for (int i = 0; i < 1000; ++i) { s.push_front(std::to_string(i)); s.push_back("x"); }
    for (int i = 0; i < 500; ++i) { s.pop_front(); }
    unsigned long total = 0;
    for (const std::string &w : s) { total += w.size(); }
    printf("%lu %s %s %lu\n", s.size(), s.front().c_str(), s[600].c_str(), total);
    return 0;
}
