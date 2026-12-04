// An array of vectors of strings, and a pointer to a vector indexed through (*p)[i] and p[0][j].
#include <cstdio>
#include <string>
#include <vector>
int main() {
    std::vector<std::string> rows[2];
    rows[1].push_back("ab"); rows[1].push_back("cde"); rows[0].push_back("f");
    printf("%lu %lu %lu %c\n", rows[1].size(), rows[0].size(), rows[1][1].size(), rows[1][0][1]);
    std::vector<int> v; v.push_back(4); v.push_back(5);
    std::vector<int> *pv = &v;
    printf("%lu %d %d\n", pv->size(), (*pv)[1], pv[0][0]);
    return 0;
}
