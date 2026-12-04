// cell.first and cell.second of a map's element, in a stream.
#include <iostream>
#include <map>
#include <string>
using namespace std;
int main() { map<string, int> m; m["a"] = 1; m["b"] = 2;
  for (auto &cell : m) cout << cell.first << cell.second << " "; cout << "\n";
  for (const auto &kv : m) { cout << kv.first << "=" << kv.second << "\n"; } return 0; }
