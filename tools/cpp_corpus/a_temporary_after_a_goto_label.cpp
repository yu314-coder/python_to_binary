// A statement a `goto` jumps back to makes its object each time it runs, not once in front of the label.
#include <iostream>
#include <string>
std::string word(int k) { return k == 1 ? std::string("one") : std::string("more"); }
int main() {
    int k = 0;
again:
    std::cout << word(k) << "\n";
    k++;
    if (k < 3) goto again;
    return 0;
}
