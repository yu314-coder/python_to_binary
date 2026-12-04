// push_back of a struct written as a brace temporary, its members read back
#include <iostream>
#include <string>
#include <vector>
struct P { std::string name; int age; };
int main() {
    std::vector<P> v;
    v.push_back(P{"ann", 30});
    v.push_back(P{"bob", 41});
    std::cout << v[1].name << " " << v[1].age << " " << v[0].name.size() << "\n";
    return 0;
}
