// c1.alive() and pc->alive() on a static method, beside set and vector sizes.
#include <cstdio>
#include <set>
#include <vector>
#include <string>
using namespace std;
struct Counter { static int live; int id; Counter() : id(++live) {} static int alive() { return live; } static const int limit = 3; };
int Counter::live = 0;
int main() { set<int> a = {5, 1, 9, 3}, b = {3, 4, 5, 6}; vector<string> x = {"p", "q"}, y = {"r"}, z;
  Counter c1, c2; Counter *pc = &c2;
  printf("%d %d %d %d %d\n", (int)a.size(), (int)b.size(), (int)x.size(), (int)y.size(), (int)z.size());
  printf("%d %d %d %d %d\n", Counter::alive(), c1.alive(), pc->alive(), Counter::limit, pc->id); return 0; }
