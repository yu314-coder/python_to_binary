// A static with a list inside its list, in a function and outside one
#include <cstdio>
struct In { int a, b; };
struct Out { int x; In in; };
int tick() { static Out o = {1, {2, 3}}; o.in.b += 1; return o.in.b; }
static const Out kept = {7, {8, 9}};
int main() { tick(); tick(); printf("%d %d %d\n", tick(), kept.in.b, kept.x); return 0; }
