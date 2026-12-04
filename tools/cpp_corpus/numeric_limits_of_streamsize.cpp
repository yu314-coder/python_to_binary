// numeric_limits<streamsize>::max(), which is how a program asks ignore() for the rest of a line.
#include <iostream>
#include <limits>
int main() { std::cout << std::numeric_limits<std::streamsize>::max() << "\n"; return 0; }
