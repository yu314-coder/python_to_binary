// A string member of an element of a member array, and of an array a pointer member reaches
#include <cstdio>
#include <string>
struct Node { std::string name; int id; };
struct Graph { Node nodes[3]; Node *extra; };
int main() {
    Graph g;
    g.nodes[0].name = "alpha"; g.nodes[1].name = "beta";
    Node more[2]; more[1].name = "gamma";
    g.extra = more;
    printf("%zu %s %zu %s\n", g.nodes[1].name.size(), g.nodes[0].name.c_str(), g.extra[1].name.size(), g.extra[1].name.c_str());
    return 0;
}
