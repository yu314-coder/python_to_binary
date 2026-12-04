// strings built from char pointers that are not literals: a variable, an element, a member, three spellings
#include <cstdio>
#include <string>
struct Named { const char *name; };
int main() {
    const char *kinds[3] = {"complete", "other", "begin"};
    const char *one = "plain";
    Named n{"member"};
    const std::string a = kinds[1];
    std::string b = one;
    std::string c = n.name;
    std::string d(kinds[2]);
    std::string e{kinds[0]};
    printf("%s %s %s %s %s %d\n", a.c_str(), b.c_str(), c.c_str(), d.c_str(), e.c_str(), (int)(a.size() + e.size()));
    return 0;
}
