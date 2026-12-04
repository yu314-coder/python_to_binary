// map<int, map<string, int>>: a default template argument inside a default template argument.
#include <cstdio>
#include <map>
#include <string>
using namespace std;
int main() { map<int, map<string, int>> grid; grid[2]["x"] = 5; printf("%d %d\n", grid[2]["x"], (int)grid.size()); return 0; }
