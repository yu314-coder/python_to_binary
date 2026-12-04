// A word where a number goes fails and leaves zero; clear() lets the word be read; a number past int fails and leaves the largest int.
#include <iostream>
#include <string>
int main() {
    int a = 5, b = 6;
    std::cin >> a;
    std::cout << a << " " << std::cin.fail() << "\n";
    std::cin.clear();
    std::string word; std::cin >> word;
    std::cin >> b;
    std::cout << word << " " << b << " " << std::cin.good() << "\n";
    int big = 1;
    std::cin >> big;
    std::cout << big << " " << std::cin.fail() << "\n";
    return 0;
}
