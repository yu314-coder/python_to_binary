// auto d = length(p); is the function the file declares, not some class's length().
#include <cstdio>
#include <string>
#include <vector>
using namespace std;
struct P { double x, y; };
double length(const P &p) { return p.x + p.y + 0.5; }
double size(int n) { return n / 4.0; }
int *find(int *a, int n, int v) { for (int i = 0; i < n; ++i) if (a[i] == v) return &a[i]; return nullptr; }
double at(int i) { return i * 1.5; }
int main() { P p{1.25, 2.0}; int arr[3] = {4, 5, 6}; string s = "abc"; vector<int> v = {1};
  auto d = length(p); auto z = size(3); auto q = find(arr, 3, 5); auto e = at(3);
  printf("%.2f %.2f %d %.2f %d %d\n", d, z, *q, e, (int)s.length(), (int)v.size()); return 0; }
