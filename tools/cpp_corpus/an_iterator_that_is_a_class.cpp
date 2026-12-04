// A container whose iterator is a class: walked by range-for and by an explicit loop of each element type.
#include <cstdio>
template <typename T>
struct Iter {
    T **blocks;
    unsigned long at;
    T &operator*() const { return blocks[at / 4][at % 4]; }
    T *operator->() const { return &blocks[at / 4][at % 4]; }
    Iter &operator++() { ++at; return *this; }
    bool operator!=(const Iter &o) const { return at != o.at; }
    bool operator==(const Iter &o) const { return at == o.at; }
};
template <typename T>
struct Chunked {
    T *blocks[4];
    T store[16];
    unsigned long n;
    Chunked() : n(0) { for (int i = 0; i < 4; ++i) { blocks[i] = &store[i * 4]; } }
    void add(const T &v) { blocks[n / 4][n % 4] = v; ++n; }
    Iter<T> begin() { Iter<T> it; it.blocks = blocks; it.at = 0; return it; }
    Iter<T> end() { Iter<T> it; it.blocks = blocks; it.at = n; return it; }
};
struct P { int a; int b; };
int main() {
    Chunked<int> c;
    for (int i = 0; i < 10; ++i) { c.add(i * i); }
    int sum = 0;
    for (int x : c) { sum += x; }
    for (Iter<int> it = c.begin(); it != c.end(); ++it) { sum += *it; }
    Chunked<P> ps;
    P p; p.a = 1; p.b = 2; ps.add(p); p.a = 3; ps.add(p);
    for (auto &q : ps) { q.b += 10; }
    for (Iter<P> it = ps.begin(); it != ps.end(); ++it) { sum += it->a + it->b; }
    printf("%d\n", sum);
    return 0;
}
