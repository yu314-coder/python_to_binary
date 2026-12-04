// Dijkstra: an adjacency list of pairs filled through a lambda, a min-heap through greater
#include <iostream>
#include <queue>
#include <vector>
#include <functional>
#include <utility>
int main() {
    int n = 4;
    std::vector<std::vector<std::pair<int, int>>> g(n);
    auto add = [&](int a, int b, int w) { g[a].push_back({b, w}); g[b].push_back({a, w}); };
    add(0, 1, 4); add(0, 2, 1); add(2, 1, 2); add(1, 3, 5);
    std::vector<int> dist(n, 1000000);
    std::priority_queue<std::pair<int, int>, std::vector<std::pair<int, int>>, std::greater<std::pair<int, int>>> pq;
    dist[0] = 0; pq.push({0, 0});
    while (!pq.empty()) {
        auto [d, u] = pq.top(); pq.pop();
        if (d > dist[u]) continue;
        for (auto [v, w] : g[u]) if (dist[u] + w < dist[v]) { dist[v] = dist[u] + w; pq.push({dist[v], v}); }
    }
    for (int d : dist) std::cout << d << ' ';
    std::cout << '\n';
    return 0;
}
