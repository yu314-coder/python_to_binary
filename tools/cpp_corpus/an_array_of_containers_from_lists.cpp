// An array of containers given brace lists: each list is a container's elements, never its constructor's arguments.
#include <cstdio>
#include <map>
#include <set>
#include <string>
#include <vector>
int main() {
    std::vector<int> rows[2] = {{7, 8}, {9}};
    std::set<int> buckets[2] = {{3, 1, 3}, {9}};
    std::map<std::string, int> tables[1] = {{{"a", 1}, {"b", 2}}};
    std::vector<std::string> words[2] = {{"x", "yy"}, {}};
    printf("%zu %zu %d %d\n", rows[0].size(), rows[1].size(), rows[0][0], rows[1][0]);
    printf("%zu %d %zu %d %zu %zu %s\n", buckets[0].size(), *buckets[0].begin(), tables[0].size(), tables[0]["b"], words[0].size(), words[1].size(), words[0][1].c_str());
    return 0;
}
