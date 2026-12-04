// A string pointer indexed, moved and indexed twice: elements, not the string's own operators.
#include <cstdio>
#include <string>
template <typename T> unsigned long total(T *first, long n) {
    unsigned long sum = 0;
    for (long i = 0; i < n; ++i) { sum += first[i].size(); }
    return sum;
}
int main() {
    std::string s[3] = {"one", "three", "fifteen"};
    printf("%lu\n", total(s, 3));
    std::string *p = s;
    printf("%s %s %c\n", p[1].c_str(), (p + 2)->c_str(), p[2][1]);
    return 0;
}
