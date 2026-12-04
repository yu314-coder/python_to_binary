// A member template that builds in place with placement new and answers a reference
#include <cstdio>
#include <cstdlib>
#include <new>
#include <string>
struct P { int x; std::string name; P(int a, std::string n) : x(a), name(n) { printf("make %d\n", a); } P(const P &o) : x(o.x), name(o.name) { printf("copy %d\n", x); } ~P() { printf("gone %d\n", x); } };
template<typename T> struct Box {
    T *room;
    int count;
    Box() { room = (T *)malloc(sizeof(T) * 4); count = 0; }
    template<typename... A> T &emplace(A... args) { new ((void *)(room + count)) T(args...); count++; return room[count - 1]; }
};
int main() {
    Box<P> b;
    b.emplace(1, "one");
    P &q = b.emplace(2, "two");
    P *first = b.room; printf("%d %s %s %d\n", b.count, first->name.c_str(), q.name.c_str(), q.x);
    b.room[1].~P(); b.room[0].~P(); free(b.room);
    return 0;
}
