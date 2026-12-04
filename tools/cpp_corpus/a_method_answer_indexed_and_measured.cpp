// A method's string answer, indexed and measured
#include <iostream>
#include <string>
struct Named {
    std::string name;
    std::string get() const { return name; }
};
int main() {
    Named n{"hello"};
    std::cout << n.get()[1] << n.get().size() << "\n";
    return 0;
}
