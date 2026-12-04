// A class template whose array member is sized by its argument, walked to its bound
#include <cstdio>
template<int N> struct Flags {
    bool f[N + 1];
    void clear() { int i = 0; while (i < N) { f[i] = 0; i = i + 1; } }
    int count() const { int c = 0; for (int i = 0; i < N; i++) c += f[i]; return c; }
};
int main() { Flags<5> a; a.clear(); a.f[2] = 1; Flags<100> b; b.clear(); b.f[70] = 1; b.f[3] = 1; printf("%d %d\n", a.count(), b.count()); return 0; }
