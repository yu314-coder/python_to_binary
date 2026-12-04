// A lambda answering one of two numbers by a comparison: its answer is the number, not the comparison.
#include <cstdio>
#include <string>
int main() {
    auto bigger = [](int a, int b) { return a > b ? a : b; };
    auto pick = [](const std::string &s, bool f) { return f && s.size() > 2 ? s.size() : 0ul; };
    auto lt = [](int a, int b) { return a < b; };
    int x = 5, y = 9;
    printf("%d %zu %d %d\n", bigger(3, 8), pick("abcd", true), (int)lt(x, y), x > y ? x : y);
    return 0;
}
