// A map of objects: each built in place by operator[], destroyed on erase and at the end
#include <cstdio>
#include <map>
#include <string>
struct Noisy {
    int v;
    Noisy() : v(0) { printf("make\n"); }
    Noisy(const Noisy &o) : v(o.v) { printf("copy %d\n", v); }
    Noisy &operator=(const Noisy &o) { v = o.v; printf("assign %d\n", v); return *this; }
    ~Noisy() { printf("gone %d\n", v); }
};
int main() {
    {
        std::map<int, Noisy> m;
        m[2].v = 20;
        m[1].v = 10;
        m.erase(2);
        printf("size %zu\n", m.size());
    }
    printf("done\n");
    return 0;
}
