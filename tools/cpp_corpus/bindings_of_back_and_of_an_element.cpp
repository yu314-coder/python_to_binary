// auto [x, y] = v.back() copies; auto &[p, q] = v[0] binds the element itself.
#include <cstdio>
#include <vector>
#include <utility>
int main() { std::vector<std::pair<int, int>> v = {{1, 2}, {5, 6}}; auto [x, y] = v.back(); auto &[p, q] = v[0]; p = 9; printf("%d %d %d\n", x, y, v[0].first); return 0; }
