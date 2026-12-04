// Methods called on references answered by a free function, a method, a map and a vector of vectors.
#include <cstdio>
#include <string>
#include <vector>
#include <map>
struct Book {
    std::string title;
    const std::string &name() const { return title; }
    std::string &edit() { return title; }
};
static std::vector<std::string> shelf;
static std::string &at(int i) { return shelf[i]; }
int main() {
    Book b; b.title = "dune";
    shelf.push_back("x"); shelf.push_back("yy");
    std::map<std::string, std::vector<int> > m;
    m["k"].push_back(3); m["k"].push_back(4);
    b.edit() += "!";
    printf("%lu %s %lu %c %lu %d\n", b.name().size(), b.name().c_str(), at(1).size(), at(1)[0], m["k"].size(), m["k"][1]);
    std::vector<std::vector<std::string> > grid(2);
    grid[1].push_back("abc");
    printf("%lu %lu %c\n", grid[1].size(), grid[1][0].size(), grid[1][0][2]);
    return 0;
}
