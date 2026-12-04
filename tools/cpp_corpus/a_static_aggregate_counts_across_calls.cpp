// A local static written with braces is one object for every call: its count goes on
#include <cstdio>
struct C { int n; };
int next_one() { static C c = {0}; return ++c.n; }
int next_two() { static C c{10}; return ++c.n; }
int main() { next_one(); next_one(); next_two(); printf("%d %d\n", next_one(), next_two()); return 0; }
