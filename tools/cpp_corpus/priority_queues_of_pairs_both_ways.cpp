// A min-heap of pairs through greater, a max-heap through less, and pairs of strings compared.
#include <cstdio>
#include <queue>
#include <vector>
#include <functional>
#include <utility>
#include <string>
int main() {
    std::priority_queue<std::pair<int, int>, std::vector<std::pair<int, int>>, std::greater<std::pair<int, int>>> lo;
    std::priority_queue<std::pair<int, int>> hi;
    int data[][2] = {{5, 1}, {2, 7}, {2, 3}, {9, 0}, {5, 0}};
    for (auto &d : data) { lo.push(std::make_pair(d[0], d[1])); hi.push(std::make_pair(d[0], d[1])); }
    while (!lo.empty()) { printf("(%d,%d)", lo.top().first, lo.top().second); lo.pop(); }
    printf(" |");
    while (!hi.empty()) { printf("(%d,%d)", hi.top().first, hi.top().second); hi.pop(); }
    std::pair<std::string, int> a("b", 1), b("a", 9);
    printf(" %d %d %d\n", a < b, a > b, a == a);
    return 0;
}
