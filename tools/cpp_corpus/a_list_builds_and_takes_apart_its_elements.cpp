// What a list copies and takes apart as it is pushed and popped at both ends.
#include <cstdio>
#include <list>
struct T {
    int v;
    T(int x) : v(x) { printf("make %d\n", v); }
    T(const T &o) : v(o.v) { printf("copy %d\n", v); }
    T &operator=(const T &o) { printf("assign %d<-%d\n", v, o.v); v = o.v; return *this; }
    ~T() { printf("drop %d\n", v); }
};
int main() {
    {
        std::list<T> l;
        l.push_back(T(1));
        l.push_front(T(2));
        l.pop_back();
        printf("size %lu\n", l.size());
    }
    return 0;
}
