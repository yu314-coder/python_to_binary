// A class's operator() answering a string, added to, written to cout, and sized.
#include <iostream>
#include <string>
struct Greet { std::string operator()(const std::string &n) const { return "hi " + n; } };
int main() { Greet g; std::string s = g("a") + "!"; std::cout << s << " " << g("b") << " " << g("c").size() << "\n"; return 0; }
