// Two strings declared in one statement, one from a count and a character, after a loop
#include <cstdio>
#include <string>
int main() { int n = 2; while (n > 0) { printf("%d", n); n--; }
    std::string a("b"), b(2, 'q'); printf("%s %s\n", a.c_str(), b.c_str()); return 0; }
