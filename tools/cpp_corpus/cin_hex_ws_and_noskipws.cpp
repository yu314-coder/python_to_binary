// cin >> hex reads a hex number, ws skips to a line's text for getline, and noskipws reads the spaces as characters.
#include <iostream>
#include <string>
int main() {
    int h; std::cin >> std::hex >> h >> std::dec;
    int d; std::cin >> d;
    std::string rest;
    std::getline(std::cin >> std::ws, rest);
    char a, b;
    std::cin >> std::noskipws >> a >> b;
    std::cout << h << " " << d << " [" << rest << "] [" << a << b << "]\n";
    return 0;
}
