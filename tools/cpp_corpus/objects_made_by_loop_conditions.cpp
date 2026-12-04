// A string answered by a call in a while, a for and a do-while condition: asked again on every pass.
#include <cstdio>
#include <string>
static int calls = 0;
static std::string next(const std::string &s, int i) { ++calls; return s.substr(i, 1); }
int main() {
    std::string s = "abcdxyz";
    int i = 0;
    while (next(s, i) != "x") { ++i; if (i > 50) { printf("ran away\n"); return 1; } }
    int j = 0;
    for (j = 0; s.substr(j, 1) != "y"; ++j) { if (j > 50) { printf("ran away\n"); return 1; } }
    int k = 0;
    do { ++k; } while (s.substr(k, 2) != "dx" && k < 50);
    printf("%d %d %d %d\n", i, j, k, calls);
    return 0;
}
