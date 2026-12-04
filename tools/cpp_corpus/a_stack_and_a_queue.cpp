// std::stack over its deque and over a vector, std::queue, each asked at both ends.
#include <cstdio>
#include <stack>
#include <queue>
#include <string>
#include <vector>
int main() {
    std::stack<int> s;
    for (int i = 0; i < 5; ++i) { s.push(i * i); }
    int top = s.top();
    s.pop();
    printf("%d %d %lu %d\n", top, s.top(), s.size(), (int)s.empty());
    std::stack<std::string, std::vector<std::string> > words;
    words.push("a"); words.push("bb"); words.top() += "!";
    printf("%s %lu\n", words.top().c_str(), words.size());
    std::queue<std::string> q;
    q.push("first"); q.push("second"); q.push("third");
    q.front() += "?";
    printf("%s %s %lu\n", q.front().c_str(), q.back().c_str(), q.size());
    q.pop();
    printf("%s\n", q.front().c_str());
    while (!q.empty()) { q.pop(); }
    printf("%d\n", (int)q.empty());
    return 0;
}
