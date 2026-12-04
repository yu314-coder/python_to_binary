// if (auto got = take(2)), if (init; cond), while (T x = next()): a name declared where it is tested.
#include <cstdio>
#include <optional>
#include <string>
#include <memory>
using namespace std;
struct Item { string name; int qty; };
optional<Item> take(int n) { if (n < 0) return nullopt; Item out{"bolt", n}; return out; }
int *find(int *a, int n, int v) { for (int i = 0; i < n; ++i) if (a[i] == v) return &a[i]; return nullptr; }
int main() { int arr[3] = {4, 5, 6};
  if (auto got = take(2)) printf("got %d %s\n", got->qty, got->name.c_str()); else printf("none\n");
  if (auto got = take(-1)) { printf("got %d\n", got->qty); } else { printf("none\n"); }
  if (auto p = find(arr, 3, 5)) printf("at %d\n", (int)(p - arr));
  if (int *p = find(arr, 3, 9)) printf("at %d\n", *p); else printf("missing\n");
  if (auto sp = make_shared<int>(7)) printf("%d\n", *sp);
  if (int k = arr[0] - 4) printf("nz %d\n", k); else printf("zero %d\n", k);
  return 0; }
