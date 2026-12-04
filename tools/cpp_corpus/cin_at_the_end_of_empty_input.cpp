// With nothing to read, a read fails and leaves its values, and getline leaves its string.
#include <iostream>
#include <string>
int main() {
    int x = 3; std::string s = "keep";
    std::cin >> x >> s;
    std::cout << x << " " << s << " " << std::cin.eof() << std::cin.fail() << "\n";
    std::string line = "z";
    std::cout << (std::getline(std::cin, line) ? 1 : 0) << " " << line << "\n";
    return 0;
}
