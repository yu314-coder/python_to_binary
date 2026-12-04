// &s[0] on an array of strings is a string pointer, and the template is copied out for string.
#include <cstdio>
#include <string>
template <typename T> int before(T *a, T *b) { return a < b; }
template <typename T> long gap(T *a, T *b) { T *c = a + 1; return (long)(b - c); }
int main() {
    std::string s[3] = {"zz", "aa", "mm"};
    printf("%d %d %ld\n", before(&s[0], &s[2]), before(&s[2], &s[0]), gap(&s[0], &s[2]));
    return 0;
}
