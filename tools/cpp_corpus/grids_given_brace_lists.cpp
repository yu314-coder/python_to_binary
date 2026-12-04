// Two-dimensional arrays of objects from nested and flat brace lists, the rest default-built.
#include <cstdio>
#include <string>
struct P { int a, b; P() : a(-1), b(-1) {} P(int x, int y) : a(x), b(y) {} };
int main() {
    std::string names[2][2] = {{"a", "b"}, {"c"}};
    std::string flat[2][3] = {"p", "q", "r", "s"};
    P ps[2][2] = {{P(1, 2), P(3, 4)}, {P(5, 6)}};
    printf("[%s][%s][%s][%s]\n", names[0][0].c_str(), names[0][1].c_str(), names[1][0].c_str(), names[1][1].c_str());
    printf("[%s][%s][%s][%s]\n", flat[0][2].c_str(), flat[1][0].c_str(), flat[1][1].c_str(), flat[1][2].c_str());
    printf("%d %d %d %d\n", ps[0][1].a, ps[1][0].b, ps[1][1].a, ps[0][0].b);
    return 0;
}
