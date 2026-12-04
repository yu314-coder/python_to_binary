// Iterators over a vector of strings compared and moved; range-for by reference and by const reference.
#include <cstdio>
#include <string>
#include <vector>
int main() {
    std::vector<std::string> v;
    v.push_back("x"); v.push_back("yy"); v.push_back("zzz");
    unsigned long total = 0;
    for (std::vector<std::string>::iterator it = v.begin(); it != v.end(); ++it) { total += it->size(); }
    std::vector<std::string>::const_iterator last = v.end() - 1;
    std::string *mid = &v[1];
    printf("%lu %s %d %ld\n", total, last->c_str(), (int)(mid < &v[2]), (long)(v.end() - v.begin()));
    for (auto &w : v) { w += "!"; }
    for (const std::string &w : v) { printf("%s %c %d\n", w.c_str(), w[0], (int)(w < "y")); }
    return 0;
}
