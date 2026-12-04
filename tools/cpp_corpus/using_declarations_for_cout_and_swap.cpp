// using std::cout and using std::swap, each naming std's
#include <iostream>
#include <string>
#include <utility>
using std::cout;
int main() {
    std::string s = "one", t = "two";
    using std::swap;
    swap(s, t);
    cout << s << " " << t << "\n";
    return 0;
}
