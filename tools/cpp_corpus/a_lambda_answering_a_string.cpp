// A lambda answering "hi " + name - a string, deduced from what it returns.
#include <iostream>
#include <string>
int main() { auto greet = [](const std::string &n) { return "hi " + n; }; std::string s = greet("a") + "!"; std::cout << s << " " << greet("b") << "\n"; return 0; }
