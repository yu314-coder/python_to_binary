// A program's own struct named less, while a priority_queue uses std's
#include <cstdio>
#include <queue>
#include <vector>
struct less { bool operator()(int a, int b) const { return a > b; } };
int main() {
    std::priority_queue<int> q;
    q.push(3); q.push(9); q.push(1);
    less mine;
    printf("%d %d\n", q.top(), (int)mine(1, 2));
    return 0;
}
