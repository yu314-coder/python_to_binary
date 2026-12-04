// for (const auto &i : sorted()) inside the class and for (auto &i : inv.sorted()) outside it.
#include <algorithm>
#include <iostream>
#include <string>
#include <vector>
using namespace std;
struct Item { string sku; int qty; };
class Inv { vector<Item> items;
public:
  void add(const Item &i) { items.push_back(i); }
  vector<Item> sorted() const { vector<Item> out = items; sort(out.begin(), out.end(), [](const Item &a, const Item &b) { return a.qty > b.qty; }); return out; }
  void report() const { for (const auto &it : sorted()) cout << it.sku << "=" << it.qty << " "; cout << "\n"; }
  const vector<Item> &all() const { return items; } };
vector<int> evens(int n) { vector<int> v; for (int i = 0; i < n; i += 2) v.push_back(i); return v; }
int main() { Inv inv; inv.add({"a", 1}); inv.add({"b", 5}); inv.report();
  for (auto &it : inv.sorted()) cout << it.sku; cout << "\n";
  for (const Item &it : inv.all()) cout << it.qty; cout << "\n";
  for (int e : evens(7)) cout << e; cout << "\n"; return 0; }
