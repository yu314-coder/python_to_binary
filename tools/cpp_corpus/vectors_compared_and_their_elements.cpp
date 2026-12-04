// a == b and a < b on two vectors, beside a[0] < a[1] on their elements.
#include <iostream>
#include <string>
#include <vector>
using namespace std;
int main() {
    vector<string> a = {"pear", "apple"}, b = {"pear", "apple"}, c = {"pear", "fig"};
    vector<int> x = {1, 2, 3}, y = {1, 2, 4}, z = {1, 2};
    cout << (a == b) << (a != c) << (a < c) << (c < a) << "\n";
    cout << (a[0] < a[1]) << (a[1] < a[0]) << (a[0] == b[0]) << (c[1] != a[1]) << "\n";
    cout << (x == y) << (x < y) << (z < x) << (x < z) << (x != z) << "\n";
    if (a[1] < c[1] && x[2] < y[2]) cout << "both\n";
}
