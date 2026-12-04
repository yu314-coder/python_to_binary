// a map indexed by an element of a char-pointer array, in a loop the array is declared outside of
#include <cstdio>
#include <map>
#include <string>
int main() {
    std::map<std::string, int> m;
    const char *names[2] = {"a", "b"};
    for (int i = 0; i < 2; i++) m[names[i]] = i + 1;
    printf("%d %d\n", m["a"], m["b"]);
    return 0;
}
