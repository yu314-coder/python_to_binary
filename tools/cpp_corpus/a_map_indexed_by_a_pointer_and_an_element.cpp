// a map indexed by a char-pointer variable and by an element - both build a string
#include <cstdio>
#include <map>
#include <string>
int main() {
    std::map<std::string, int> m;
    const char *one = "a";
    m[one] = 5;
    const char *names[2] = {"a", "b"};
    m[names[1]] = 7;
    printf("%d %d\n", m["a"], m["b"]);
    return 0;
}
