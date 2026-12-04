// An array of strings, its elements joined with + and compared with <
#include <iostream>
#include <string>
int main() {
    std::string names[3];
    names[0] = "ann"; names[1] = "bob";
    std::string joined = names[0] + "+" + names[1];
    std::cout << joined << " " << (names[0] < names[1]) << "\n";
    return 0;
}
