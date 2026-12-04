// An aggregate whose first member is a vector, built from braces
#include <iostream>
#include <string>
#include <vector>
struct Bag {
    std::vector<int> items;
    std::string label;
    int weight = 3;
};
int main() {
    Bag b{{4, 5, 6}, "bag"};
    std::cout << b.items.size() << " " << b.label << " " << b.weight << "\n";
    return 0;
}
