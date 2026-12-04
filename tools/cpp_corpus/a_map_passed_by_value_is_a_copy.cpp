// A map passed by value is a copy the function cannot change the caller's through
#include <cstdio>
#include <map>
void bump(std::map<int, int> m) { m[1] = 99; }
int main() { std::map<int, int> a; a[1] = 1; bump(a); printf("%d\n", a[1]); return 0; }
