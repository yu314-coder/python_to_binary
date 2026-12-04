// (*p).m() on pointers to a struct and to a string.
#include <cstdio>
#include <string>
struct Box { int v; int get() const { return v; } };
int main() {
    Box b; b.v = 4;
    Box *pb = &b;
    std::string s = "hey";
    std::string *ps = &s;
    printf("%d %lu %s\n", (*pb).get(), (*ps).size(), (*ps).c_str());
    return 0;
}
