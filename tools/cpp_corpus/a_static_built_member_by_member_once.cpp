// A static whose list is written member by member is written once, not on every call
#include <cstdio>
#include <string>
struct S { std::string name; int n; };
std::string record(int i) {
    static S s{"a", 0};
    s.n += i;
    s.name += std::to_string(i);
    return s.name + ":" + std::to_string(s.n);
}
int main() { record(1); record(2); printf("%s\n", record(3).c_str()); return 0; }
