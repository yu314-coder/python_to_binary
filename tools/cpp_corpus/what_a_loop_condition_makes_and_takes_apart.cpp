// What a loop's condition builds is taken apart before the body runs; continue and break in each kind of loop.
#include <cstdio>
#include <string>
struct T {
    int v;
    T(int x) : v(x) { printf("make %d\n", v); }
    T(const T &o) : v(o.v) { printf("copy %d\n", v); }
    ~T() { printf("drop %d\n", v); }
    bool small() const { return v < 3; }
};
static T at(int i) { return T(i); }
int main() {
    int i = 0;
    while (at(i).small()) { printf("body %d\n", i); ++i; }
    int j = 0;
    do { ++j; if (j == 2) { printf("skip\n"); continue; } printf("did %d\n", j); } while (at(j).small());
    for (int k = 0; at(k).v < 4; ++k) { if (k == 1) { continue; } if (k == 3) { break; } printf("k %d\n", k); }
    std::string s = "a";
    int n = 0;
    for (std::string t = "x"; (s + t).size() < 6; s = s + "b") { ++n; for (int m = 0; std::to_string(m) != "2"; ++m) { ++n; } }
    printf("%s %d\n", s.c_str(), n);
    return 0;
}
