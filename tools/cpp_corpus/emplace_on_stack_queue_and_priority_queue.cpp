// emplace on a stack of pairs, a queue of strings and a priority_queue of a class
#include <cstdio>
#include <queue>
#include <stack>
#include <string>
#include <utility>
#include <vector>
struct Job { int pri; std::string name; Job(int p, const char *n) : pri(p), name(n) { printf("job %d\n", p); } bool operator<(const Job &o) const { return pri < o.pri; } };
int main() {
    std::stack<std::pair<int, int>> st; st.emplace(1, 2); st.emplace(3, 4);
    std::queue<std::string> q; q.emplace(3, 'x'); q.emplace("hi");
    std::priority_queue<Job> pq; pq.emplace(2, "b"); pq.emplace(9, "z"); pq.emplace(5, "m");
    printf("%d %d | %s %s | %d %s\n", st.top().first, st.top().second, q.front().c_str(), q.back().c_str(), pq.top().pri, pq.top().name.c_str());
    return 0;
}
