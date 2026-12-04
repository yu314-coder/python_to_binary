// while (cin >> x) reads until the input ends, across lines and spaces, and leaves eof set.
#include <iostream>
int main() {
    long total = 0; int x; int count = 0;
    while (std::cin >> x) { total += x; count++; }
    std::cout << count << " " << total << " " << std::cin.eof() << "\n";
    return 0;
}
