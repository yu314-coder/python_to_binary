// `c ? f(make(1)) : f(make(2));` as a statement, and a throw as the arm of a conditional: one arm runs.
#include <cstdio>
#include <stdexcept>
#include <string>
void say(const std::string &s) { printf("%s\n", s.c_str()); }
std::string make(int i) { printf("[make %d]", i); return "m" + std::to_string(i); }
int checked(int x) { return x >= 0 ? x : throw std::invalid_argument("negative " + std::to_string(x)); }
int main() {
    for (int i = 0; i < 2; i++) { i ? say(make(1)) : say(make(2)); }
    bool go = true;
    go && (say(make(3)), true);
    try {
        printf("%d\n", checked(4));
        printf("%d\n", checked(-2));
    } catch (const std::invalid_argument &e) {
        printf("caught %s\n", e.what());
    }
    return 0;
}
