// `graph["a"].insert("b");` - a method answering an object, called on what a container's [] reaches and its answer dropped.
#include <iostream>
#include <map>
#include <set>
#include <string>
using namespace std;
int main() {
    map<string, set<string>> graph;
    graph["a"].insert("b"); graph["a"].insert("c"); graph["b"].insert("a"); graph["a"].insert("b");
    for (const auto &kv : graph) { cout << kv.first << ":"; for (const auto &s : kv.second) cout << s; cout << " "; }
    cout << graph["a"].size() << "\n";
    return 0;
}
