// What stack, queue and priority_queue copy, assign and take apart, step by step.
#include <cstdio>
#include <stack>
#include <queue>
struct T {
    int v;
    T(int x) : v(x) { printf("make %d\n", v); }
    T(const T &o) : v(o.v) { printf("copy %d\n", v); }
    T &operator=(const T &o) { printf("assign %d<-%d\n", v, o.v); v = o.v; return *this; }
    ~T() { printf("drop %d\n", v); }
    bool operator<(const T &o) const { return v < o.v; }
};
int main() {
    {
        std::stack<T> s;
        s.push(T(1)); s.push(T(2));
        s.pop();
        std::queue<T> q;
        q.push(T(3)); q.push(T(4));
        q.pop();
        std::priority_queue<T> p;
        p.push(T(5)); p.push(T(9)); p.push(T(7));
        printf("top %d\n", p.top().v);
        p.pop();
        printf("top %d\n", p.top().v);
    }
    return 0;
}
