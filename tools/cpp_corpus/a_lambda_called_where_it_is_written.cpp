// A lambda called where it is written, capturing by reference and building a string.
#include <iostream>
#include <string>
int main() {
    int n = 3;
    const std::string s = [&] { std::string r; for (int i = 0; i < n; i++) r += "ab"; return r; }();
    int k = [](int a) { return a * 7; }(6);
    std::cout << s << " " << k << "\n";
    return 0;
}
