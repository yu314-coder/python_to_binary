// `static Counter c{5};` runs the constructor once, on the first call
#include <cstdio>
struct Counter { int n; Counter(int s) : n(s) {} int up() { return ++n; } };
int next_one() { static Counter c{5}; return c.up(); }
int main() { next_one(); next_one(); printf("%d\n", next_one()); return 0; }
