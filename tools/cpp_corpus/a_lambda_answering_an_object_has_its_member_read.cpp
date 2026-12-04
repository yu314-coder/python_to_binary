// A lambda whose answer is an object of a class, with a member taken off the answer.
#include <cstdio>
struct P { int x, y; };
int main() { auto mk = [](int a) -> P { return P{a, a + 1}; }; printf("%d\n", mk(2).y); return 0; }
