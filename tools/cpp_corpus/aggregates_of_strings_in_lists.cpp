// Structs of strings and ints from brace lists: declared, nested, pushed as {..} and listed in a vector.
#include <cstdio>
#include <string>
#include <vector>
struct Person { std::string name; int age; };
struct Team { std::string title; std::vector<Person> people; };
int main() {
    Person a{"Ann", 30};
    Person b = {"Bob", 41};
    Team t{"blue", {}};
    t.people.push_back(a);
    t.people.push_back(b);
    t.people.push_back({"Cy", 7});
    std::vector<Person> more = {{"Di", 1}, {"Ed", 2}};
    int total = 0;
    for (const Person &p : t.people) { total += p.age; }
    printf("%s %lu %d %s %s %lu\n", t.title.c_str(), t.people.size(), total, t.people[2].name.c_str(), more[1].name.c_str(), more.size());
    return 0;
}
