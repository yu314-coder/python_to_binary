// A member given its value in braces where it is declared, left out of a list
#include <iostream>
#include <string>
struct S { std::string s; int n{8}; std::string t{"dflt"}; };
int main() {
    S x{"a"};
    std::cout << x.s << " " << x.n << " " << x.t << "\n";
    return 0;
}
