// Breadth-first search over a grid of strings, distances in a vector of vectors
#include <iostream>
#include <vector>
#include <queue>
#include <string>
int main() {
    std::vector<std::string> grid = {"..#", ".#.", "..."};
    int R = 3, C = 3;
    std::vector<std::vector<int>> dist(R, std::vector<int>(C, -1));
    std::queue<std::pair<int, int>> q; q.push({0, 0}); dist[0][0] = 0;
    int dr[] = {1, -1, 0, 0}, dc[] = {0, 0, 1, -1};
    while (!q.empty()) {
        auto [r, c] = q.front(); q.pop();
        for (int k = 0; k < 4; k++) {
            int nr = r + dr[k], nc = c + dc[k];
            if (nr < 0 || nc < 0 || nr >= R || nc >= C || grid[nr][nc] == '#' || dist[nr][nc] != -1) continue;
            dist[nr][nc] = dist[r][c] + 1; q.push({nr, nc});
        }
    }
    std::cout << dist[2][2] << " " << dist[1][2] << "\n";
    return 0;
}
