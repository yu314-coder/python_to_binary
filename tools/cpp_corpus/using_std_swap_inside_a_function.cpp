// using std::swap inside a function finds std's for strings; the program's own is for ints
#include <cstdio>
#include <vector>
#include <string>
void swap(int &a, int &b) { int t = a; a = b; b = t; printf("mine\n"); }
int main() {
    std::string s = "one", t = "two";
    using std::swap;
    swap(s, t);
    int x = 1, y = 2;
    std::swap(x, y);
    printf("%s %s %d %d\n", s.c_str(), t.c_str(), x, y);
    return 0;
}
