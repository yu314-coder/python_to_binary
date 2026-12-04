// An aggregate of a vector and two strings given fewer values than members
#include <iostream>
#include <string>
#include <vector>
struct Rec {
    std::vector<int> v;
    std::string a;
    std::string b;
};
struct Two {
    std::string name;
    std::vector<std::string> tags;
    int n = 7;
};
int main() {
    Rec r{{1, 2}, "x"};
    std::cout << r.v.size() << " [" << r.a << "] [" << r.b << "]\n";
    Two t{"t"};
    std::cout << t.name << " " << t.tags.size() << " " << t.n << "\n";
    Two u{"u", {"p", "q"}};
    std::cout << u.name << " " << u.tags.size() << u.tags[1] << " " << u.n << "\n";
    return 0;
}
