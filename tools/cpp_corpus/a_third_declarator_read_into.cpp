// `int a, b, c; in >> c;` - `c` has no type in front of it, and is still the `int` declared here and not a `char c` in some header.
#include <iostream>
#include <sstream>
#include <string>
using namespace std;
int main() {
    istringstream in("1 2 3 4 5 6");
    int a = -1, b = -1, c = -1;
    in >> a; in >> b; in >> c;
    int q = -1; int c2 = -1, d = -1, e = -1;
    in >> q; in >> d; in >> e;
    cout << a << b << c << q << d << e << "\n";
    return 0;
}
