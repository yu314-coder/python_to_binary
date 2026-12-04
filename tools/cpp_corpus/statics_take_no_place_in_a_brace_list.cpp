// Statics of every kind beside members a brace list fills
#include <iostream>
#include <string>
struct S {
    static int count;
    static const int limit = 9;
    int a;
    std::string b;
    static std::string tag;
};
int S::count = 42;
std::string S::tag = "T";
int main() {
    S s{3, "x"};
    std::cout << s.a << " " << s.b << " " << S::count << S::limit << S::tag << "\n";
    return 0;
}
