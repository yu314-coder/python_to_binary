// std::swap is std's even where the program has a swap of its own
#include <cstdio>
#include <map>
void swap(int &a, int &b) { int t = a; a = b; b = t; printf("mine\n"); }
int main() { int x = 1, y = 2; swap(x, y); std::swap(x, y); printf("%d %d\n", x, y); return 0; }
