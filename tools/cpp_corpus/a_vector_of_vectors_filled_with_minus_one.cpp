// A vector of vectors filled with -1, one element set
#include <iostream>
#include <vector>
int main() {
    std::vector<std::vector<int>> dist(3, std::vector<int>(3, -1));
    dist[2][2] = 4;
    std::cout << dist[2][2] << "\n";
    return 0;
}
