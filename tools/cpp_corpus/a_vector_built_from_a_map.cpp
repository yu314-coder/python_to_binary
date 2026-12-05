// A vector built from a map's begin() and end(): each element is a copy of what the iterator's own * answers.
#include <iostream>
#include <map>
#include <string>
#include <vector>
using namespace std;
int main() {
    map<string, int> counts; counts["b"] = 2; counts["a"] = 5; counts["c"] = 1;
    vector<pair<string, int>> all(counts.begin(), counts.end());
    for (const auto &p : all) cout << p.first << p.second << " ";
    cout << all.size() << "\n";
    return 0;
}
