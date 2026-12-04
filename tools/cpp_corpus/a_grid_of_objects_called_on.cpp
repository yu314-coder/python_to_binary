// Methods called on elements of two-dimensional arrays of a struct and of strings.
#include <cstdio>
#include <string>
struct Cell {
    int v;
    int twice() const { return v * 2; }
    void set(int x) { v = x; }
};
int main() {
    Cell grid[2][3];
    for (int i = 0; i < 2; ++i) { for (int j = 0; j < 3; ++j) { grid[i][j].set(i * 10 + j); } }
    std::string names[2][2] = {{"a", "b"}, {"c", "dd"}};
    printf("%d %d %lu %s\n", grid[1][2].twice(), grid[0][1].v, names[1][1].size(), names[1][0].c_str());
    return 0;
}
