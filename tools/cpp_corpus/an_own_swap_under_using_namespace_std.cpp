// A program's own swap for ints, called under using namespace std
#include <cstdio>
#include <map>
using namespace std;
void swap(int &a, int &b) { int t = a; a = b; b = t; printf("mine\n"); }
int main() { int x = 1, y = 2; swap(x, y); printf("%d %d\n", x, y); return 0; }
