// `int get(int i) const { return v.at(i); }` when `at` throws: nothing is read through what it handed back.
#include <iostream>
#include <vector>
#include <stdexcept>
using namespace std;
struct Box { vector<int> v; int get(int i) const { return v.at(i); } };
int first(const vector<int> &v) { return v.at(0); }
int main() {
    Box b; b.v.push_back(4);
    cout << b.get(0) << "\n";
    try { int x = b.get(3); cout << x << "\n"; } catch (const out_of_range &) { cout << "range\n"; }
    vector<int> e;
    try { int y = first(e); cout << y << "\n"; } catch (const out_of_range &) { cout << "empty\n"; }
    return 0;
}
