// got->value() on an optional<Item> is Item::value, not the optional's own value().
#include <iostream>
#include <optional>
#include <string>
using namespace std;
struct Item { string name; int qty; double value() const { return qty * 2.5; } };
optional<Item> take(int n) { if (n < 0) return nullopt; Item out{"bolt", n}; return out; }
int main() { if (auto got = take(2)) cout << "got " << got->qty << " " << got->name << " worth " << got->value() << "\n";
  cout << take(-1).has_value() << "\n"; return 0; }
