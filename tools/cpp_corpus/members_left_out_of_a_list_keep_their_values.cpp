// A member left out of a brace list takes the value its class gives it
#include <iostream>
#include <string>
struct S { std::string s; int n = 5; double d = 2.5; int z; };
int main() {
    S x{"a"};
    std::cout << x.s << " " << x.n << " " << x.d << " " << x.z << "\n";
    S y{"b", 9};
    std::cout << y.s << " " << y.n << " " << y.d << " " << y.z << "\n";
    return 0;
}
