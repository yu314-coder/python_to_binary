// Two range-fors, the inner one over row.second - a member, not a name.
#include <cstdio>
#include <map>
#include <string>
using namespace std;
int main() { map<int, map<string, int>> grid; grid[2]["x"] = 5; grid[1]["y"] = 6;
  for (auto &row : grid) for (auto &cell : row.second) printf("%d %s %d\n", row.first, cell.first.c_str(), cell.second); return 0; }
