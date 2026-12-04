// while (cin.get(c)) asks the stream whether the read worked, as while (cin >> c) does.
#include <iostream>
int main() { char c; int n = 0; while (std::cin.get(c)) n++; std::cout << n << "\n"; if (std::cin >> c) std::cout << "more\n"; return 0; }
