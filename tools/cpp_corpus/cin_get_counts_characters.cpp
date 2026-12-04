// while (cin.get(c)) takes every character, spaces and newlines included.
#include <iostream>
int main() {
    char c; int spaces = 0, letters = 0;
    while (std::cin.get(c)) { if (c == ' ') spaces++; else if (c != '\n') letters++; }
    std::cout << spaces << " " << letters << "\n";
    return 0;
}
