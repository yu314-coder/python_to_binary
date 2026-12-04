// priority_queue largest first, smallest first, by a comparison object, of strings, and built from a range.
#include <cstdio>
#include <queue>
#include <vector>
#include <string>
#include <functional>
struct Job { int pri; int id; };
struct ByPri { bool operator()(const Job &a, const Job &b) const { return a.pri < b.pri; } };
int main() {
    std::priority_queue<int> pq;
    int xs[] = {5, 1, 8, 3, 9, 2, 8};
    for (int x : xs) { pq.push(x); }
    while (!pq.empty()) { printf("%d ", pq.top()); pq.pop(); }
    printf("\n");
    std::priority_queue<int, std::vector<int>, std::greater<int> > mins;
    for (int x : xs) { mins.push(x); }
    while (!mins.empty()) { printf("%d ", mins.top()); mins.pop(); }
    printf("\n");
    std::priority_queue<Job, std::vector<Job>, ByPri> jobs;
    for (int i = 0; i < 8; ++i) { Job j; j.pri = (i * 7) % 4; j.id = i; jobs.push(j); }
    while (!jobs.empty()) { printf("%d:%d ", jobs.top().pri, jobs.top().id); jobs.pop(); }
    printf("\n");
    std::priority_queue<std::string> names;
    names.push("pear"); names.push("apple"); names.push("zoo"); names.push("fig");
    while (!names.empty()) { printf("%s ", names.top().c_str()); names.pop(); }
    printf("\n");
    std::vector<int> v(xs, xs + 7);
    std::priority_queue<int> built(v.begin(), v.end());
    printf("%d %lu\n", built.top(), built.size());
    return 0;
}
