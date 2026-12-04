// An aggregate of a vector and two strings, built from braces
#include <iostream>
#include <string>
#include <vector>
struct Rec {
    std::vector<std::string> tags;
    std::string first;
    std::string second;
};
int main() {
    Rec r{{"a", "b"}, "one", "two"};
    std::cout << r.tags.size() << " " << r.first << " " << r.second << "\n";
    return 0;
}
