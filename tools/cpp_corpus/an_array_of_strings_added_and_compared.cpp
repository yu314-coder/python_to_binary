// An array of strings from a brace list: elements added, compared and indexed; the array moved along.
#include <cstdio>
#include <string>
int main() {
    std::string s[3] = {"zz", "aa", "mmm"};
    std::string joined = s[0] + s[1];
    printf("%lu %s %d %c %d\n", s[2].size(), joined.c_str(), (int)(s[0] < s[1]), s[2][0], (int)(s[1] == "aa"));
    std::string *end = s + 3;
    long n = end - s;
    printf("%ld %s\n", n, (s + 1)->c_str());
    return 0;
}
