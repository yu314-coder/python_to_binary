// a == b, a != c, c < a and == nullopt on optionals, and *a read through.
#include <iostream>
#include <optional>
#include <string>
using namespace std;
int main() {
    optional<int> a = 3, b = 3, c;
    cout << (a == b) << (a != c) << (c < a) << (a < c) << (c == nullopt) << (a != nullopt) << "\n";
    cout << *a + 1 << " " << a.value_or(9) << c.value_or(9) << "\n";
    optional<string> s = string("set");
    cout << s->size() << *s << (s == nullopt) << "\n";
    *a = 10;
    cout << *a << (a == b) << "\n";
}
