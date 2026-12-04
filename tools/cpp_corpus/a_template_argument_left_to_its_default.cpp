// A class template's default argument, naming the parameter before it, and one given instead.
#include <cstdio>
#include <vector>
template <typename T>
struct Box { T v; Box() : v(0) {} void put(const T &x) { v = x; } T get() const { return v; } };
template <typename T, typename H = Box<T> >
class Wrapper {
public:
    H held;
    void put(const T &x) { held.put(x); }
    T get() const { return held.get(); }
};
template <typename T>
struct Twice { T v; Twice() : v(0) {} void put(const T &x) { v = x * 2; } T get() const { return v; } };
int main() {
    Wrapper<int> a;
    Wrapper<int, Twice<int> > b;
    Wrapper<double> c;
    a.put(3); b.put(3); c.put(1.5);
    printf("%d %d %.1f\n", a.get(), b.get(), c.get());
    return 0;
}
