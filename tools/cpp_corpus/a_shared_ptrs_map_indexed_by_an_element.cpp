// the same through a shared_ptr: s->m[names[i]] builds the key string the map wants
#include <cstdio>
#include <map>
#include <memory>
#include <string>
struct S { std::map<std::string, int> m; };
int main() {
    auto s = std::make_shared<S>();
    const char *names[2] = {"a", "b"};
    for (int i = 0; i < 2; i++) s->m[names[i]] = i + 1;
    printf("%d %d\n", s->m["a"], s->m["b"]);
    return 0;
}
