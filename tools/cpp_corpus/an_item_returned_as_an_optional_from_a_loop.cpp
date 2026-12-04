// return out; from inside a range-for, in a function answering optional<Item>.
#include <iostream>
#include <optional>
#include <vector>
#include <string>
using namespace std;
struct Item { string id; int qty; };
optional<Item> take(vector<Item> &items, int n) {
    for (auto &it : items) if (it.qty >= n) { Item out = it; out.qty = n; return out; }
    return nullopt;
}
int main() {
    vector<Item> v; v.push_back({"a", 5});
    cout << take(v, 2).has_value() << take(v, 9).has_value() << "\n";
    if (auto got = take(v, 3)) cout << got->id << got->qty << "\n";
}
