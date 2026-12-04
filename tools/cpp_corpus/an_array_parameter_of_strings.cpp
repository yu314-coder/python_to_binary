// An array parameter is a pointer: elements sized, appended, and a reference bound to one.
#include <cstdio>
#include <string>
static unsigned long widest(const std::string arr[], int n) {
    unsigned long best = 0;
    for (int i = 0; i < n; ++i) { if (arr[i].size() > best) { best = arr[i].size(); } }
    return best;
}
static std::string joined(std::string *parts, int n) {
    std::string out;
    for (int i = 0; i < n; ++i) { out += parts[i]; if (i + 1 < n) { out += ","; } }
    return out;
}
int main() {
    std::string s[3] = {"a", "bbb", "cc"};
    std::string &middle = s[1];
    middle += "!";
    printf("%lu %s %s\n", widest(s, 3), joined(s, 3).c_str(), (s[0] + s[2]).c_str());
    return 0;
}
