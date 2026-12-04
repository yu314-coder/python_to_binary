// A variant holding an int, then a string: get, index and holds_alternative
#include <iostream>
#include <variant>
#include <string>
int main() {
    std::variant<int, std::string> v = 42;
    std::cout << std::get<int>(v) << " " << v.index() << "\n";
    v = std::string("hi");
    std::cout << std::get<std::string>(v) << " " << v.index() << " " << std::holds_alternative<int>(v) << "\n";
    return 0;
}
