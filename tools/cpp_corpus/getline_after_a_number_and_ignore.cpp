// A number, ignore() to the end of its line, then getline() to the end - an empty line and a last line with no newline included.
#include <iostream>
#include <string>
#include <limits>
int main() {
    int n; std::cin >> n;
    std::cin.ignore(std::numeric_limits<std::streamsize>::max(), '\n');
    std::string line; int lines = 0;
    while (std::getline(std::cin, line)) { lines++; std::cout << "[" << line << "]"; }
    std::cout << "\n" << n << " " << lines << "\n";
    return 0;
}
