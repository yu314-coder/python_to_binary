// cin reads an int, a word, a double, a long long, an unsigned and a char in one chain, and the next read at the end fails and leaves its value.
#include <iostream>
#include <string>
int main() {
    int n; std::string name; double d; long long big; unsigned u; char c;
    std::cin >> n >> name >> d >> big >> u >> c;
    std::cout << n * 2 << " " << name << " " << d << " " << big << " " << u << " " << c << "\n";
    int more = 7;
    std::cin >> more;
    std::cout << more << " " << std::cin.fail() << " " << std::cin.eof() << "\n";
    return 0;
}
