// auto [r, c] = q.front() on a queue of pairs, and again after a pop.
#include <cstdio>
#include <queue>
#include <utility>
int main() { std::queue<std::pair<int, int>> q; q.push({1, 2}); q.push({3, 4}); auto [r, c] = q.front(); q.pop(); auto [a, b] = q.front(); printf("%d %d %d %d\n", r, c, a, b); return 0; }
