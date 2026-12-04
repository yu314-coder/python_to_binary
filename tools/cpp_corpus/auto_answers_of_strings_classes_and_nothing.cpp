// auto answers of a string, a class, a bool, a char, a literal, and nothing at all
#include <iostream>
#include <string>
struct P { int x, y; };
auto greet(const std::string &who) { return "hi " + who; }
auto make(int a) { return P{a, a * 2}; }
auto even(int a) { return a % 2 == 0; }
auto shout(const std::string &s) { std::cout << s << "!\n"; }
auto letter() { return 'q'; }
auto text() { return "plain"; }
int main() {
    std::cout << greet("bob") << " " << make(3).y << " " << even(4) << even(3) << " " << letter() << text() << "\n";
    shout("done");
    return 0;
}
