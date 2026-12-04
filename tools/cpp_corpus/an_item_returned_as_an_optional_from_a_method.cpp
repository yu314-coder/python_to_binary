// return out; on an Item from a method answering optional<Item> builds the optional.
#include <iostream>
#include <string>
#include <optional>
#include <vector>
using namespace std;
struct Item { string id; string name; int qty; double price; double value() const { return qty * price; } };
class Inv {
    vector<Item> items;
public:
    bool add(const Item &i) { items.push_back(i); return true; }
    optional<Item> take(const string &id, int n) {
        for (auto &it : items) if (it.id == id && it.qty >= n) { it.qty -= n; Item out = it; out.qty = n; return out; }
        return nullopt;
    }
};
int main() {
    Inv inv;
    cout << inv.add({"A1", "bolt", 50, 0.25}) << "\n";
    if (auto got = inv.take("A1", 2)) cout << "got " << got->qty << " " << got->name << " worth " << got->value() << "\n";
    cout << inv.take("C3", 2).has_value() << inv.take("A1", 1).has_value() << "\n";
}
