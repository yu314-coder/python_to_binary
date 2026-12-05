// `pair<string, int> p = *it;` - the star is the iterator's own, and the copy is of the element.
#include <iostream>
#include <map>
#include <string>
using namespace std;
int main() {
    map<string, int> m; m["a"] = 1; m["b"] = 2;
    auto it = m.begin();
    pair<string, int> p = *it;
    ++it;
    cout << p.first << p.second << "\n";
    return 0;
}
