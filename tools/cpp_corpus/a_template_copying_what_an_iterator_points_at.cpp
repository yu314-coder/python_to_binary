// The same inside a function template handed a map's iterators.
#include <iostream>
#include <map>
#include <string>
using namespace std;
template <typename It> int total(It first, It last) { int t = 0; while (first != last) { pair<string, int> one = *first; t += one.second; ++first; } return t; }
int main() {
    map<string, int> m; m["a"] = 1; m["b"] = 2;
    cout << total(m.begin(), m.end()) << "\n";
    return 0;
}
