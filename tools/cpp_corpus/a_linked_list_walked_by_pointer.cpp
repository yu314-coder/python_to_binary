// A list walked node to node: the pointers compared and moved, the nodes compared by their operator<.
#include <cstdio>
#include <string>
struct Node {
    std::string name;
    Node *next;
    bool operator==(const Node &o) const { return name == o.name; }
    bool operator<(const Node &o) const { return name < o.name; }
};
int main() {
    Node c; c.name = "c"; c.next = nullptr;
    Node b; b.name = "b"; b.next = &c;
    Node a; a.name = "a"; a.next = &b;
    int n = 0;
    for (Node *cur = &a; cur != nullptr; cur = cur->next) { n++; }
    Node *walk = &a;
    while (walk->next != nullptr) { walk = walk->next; }
    Node *first = &a;
    printf("%d %s %d %d\n", n, walk->name.c_str(), (int)(*first < *walk), (int)(first < walk || first > walk || first == walk));
    return 0;
}
