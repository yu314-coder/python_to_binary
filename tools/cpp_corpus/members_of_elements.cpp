// Members of vector and map elements assigned and called on, through . and ->.
#include <cstdio>
#include <string>
#include <vector>
#include <map>
struct Tag { std::string label; int weight() const { return (int)label.size(); } };
struct Item { std::string name; Tag tag; Tag *also; };
int main() {
    std::vector<Item> items(2);
    items[0].name = "apple"; items[0].tag.label = "red"; items[1].name = "fig"; items[1].tag.label = "purple";
    items[0].also = &items[1].tag; items[1].also = &items[0].tag;
    std::map<std::string, Item> byName;
    byName["x"] = items[1];
    printf("%s %lu %d %d %s\n", items[0].name.c_str(), items[1].name.size(), items[1].tag.weight(), items[0].also->weight(), byName["x"].tag.label.c_str());
    Item *p = &items[0];
    printf("%lu %s\n", (*p).tag.label.size(), p->tag.label.c_str());
    return 0;
}
