// A map keyed by strings looked up by a literal: the key a lookup builds is taken apart, and the map keeps its own.
#include <cstdio>
#include <map>
#include <string>
struct State { std::string name; long long size; };
int main() {
    std::map<std::string, State> t;
    std::string id = "one";
    t[id] = {"first", 5};
    t["two"].size = 11;
    State &got = t[id];
    State &other = t["two"];
    printf("%s %d|%d %d\n", got.name.c_str(), (int)got.size, (int)other.size, (int)t.size());
    return 0;
}
