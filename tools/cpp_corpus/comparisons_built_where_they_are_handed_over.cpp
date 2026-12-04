// A comparison object built where it is handed to sort, and one called where it is built.
#include <cstdio>
#include <algorithm>
#include <vector>
#include <string>
struct ByLen { bool operator()(const std::string &a, const std::string &b) const { return a.size() < b.size(); } };
struct Desc { bool operator()(int a, int b) const { return a > b; } };
int main() {
    std::vector<std::string> w;
    w.push_back("pear"); w.push_back("fig"); w.push_back("banana");
    std::sort(w.begin(), w.end(), ByLen());
    std::vector<int> v;
    v.push_back(3); v.push_back(9); v.push_back(1);
    std::sort(v.begin(), v.end(), Desc());
    printf("%s %s %s %d %d %d %d\n", w[0].c_str(), w[1].c_str(), w[2].c_str(), v[0], v[1], v[2], (int)Desc()(2, 1));
    return 0;
}
