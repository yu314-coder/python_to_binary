// The swap template on a struct holding a string, which then grows
#include <cstdio>
#include <string>
struct Item { std::string name; int n; };
template<typename T> void myswap(T &a, T &b) { T held = a; a = b; b = held; }
int main() { Item a{"apple", 1}, b{"banana", 2}; myswap(a, b); a.name += "?"; printf("%s %d %s %d\n", a.name.c_str(), a.n, b.name.c_str(), b.n); return 0; }
