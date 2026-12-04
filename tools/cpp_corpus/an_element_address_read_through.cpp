// Pointers to elements of an array of strings, subtracted and read through with -> and (*p).
#include <cstdio>
#include <string>
int main() {
    std::string s[3] = {"zz", "aa", "mm"};
    std::string *first = &s[0];
    std::string *last = &s[2];
    printf("%ld %s %s\n", (long)(last - first), first->c_str(), (*last).c_str());
    return 0;
}
