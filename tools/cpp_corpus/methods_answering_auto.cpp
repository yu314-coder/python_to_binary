// Methods answering auto: a member, a reference to one, a const reference, a product, a pointer
#include <iostream>
#include <string>
#include <vector>
struct Bag {
    std::vector<int> items;
    std::string label;
    double scale = 1.5;
    auto count() const { return items.size(); }
    auto &first() { return items[0]; }
    const auto &name() const { return label; }
    auto scaled(int i) const { return items[i] * scale; }
    auto data() { return items.data(); }
};
int main() {
    Bag b{{4, 5, 6}, "bag"};
    b.first() = 40;
    std::cout << b.count() << " " << b.first() << " " << b.name() << " " << b.scaled(1) << " " << *(b.data() + 2) << "\n";
    auto n = b.count();
    std::cout << n * 2 << " " << b.name().size() << "\n";
    return 0;
}
