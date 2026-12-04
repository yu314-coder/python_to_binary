// auto t = q.front() is a copy of the element, not a reference to it.
#include <cstdio>
#include <queue>
#include <vector>
#include <utility>
int main() { std::queue<std::pair<int, int>> q; q.push({1, 2}); std::pair<int, int> p = q.front(); auto t = q.front(); std::vector<std::pair<int,int>> v = {{7, 8}}; auto b = v.back(); printf("%d %d %d %d\n", p.first, t.second, b.first, b.second); return 0; }
