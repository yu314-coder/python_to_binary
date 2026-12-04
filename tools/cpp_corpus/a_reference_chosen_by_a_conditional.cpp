// `return c ? a : b;` in a function answering a reference: the object chosen, not a copy of it - written through, it is the member that changes.
#include <cstdio>
#include <string>
static const std::string &pick(const std::string &a, const std::string &b) { return a.size() >= b.size() ? a : b; }
struct Box { std::string l, r; std::string &side(bool left) { return left ? l : r; } };
int main() { std::string x = "ab", y = "cdef";
    Box b{"L", "R"}; b.side(false) += "!"; b.side(true) += "?";
    printf("%s %d %s %s\n", pick(x, y).c_str(), (int)pick(y, x).size(), b.l.c_str(), b.r.c_str()); return 0; }
