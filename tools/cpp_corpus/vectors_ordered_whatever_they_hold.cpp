// One vector comes before another by its elements, whatever they are - and a vector of pointers, which is never compared, still builds.
#include <iostream>
#include <string>
#include <vector>
using namespace std;
struct Ver { int a; int b; bool operator<(const Ver &o) const { return a < o.a || (a == o.a && b < o.b); } };
struct Shape { int n; };
int main() {
    vector<string> a = {"pear", "apple"}, b = {"pear", "fig"};
    vector<int> c = {1, 2, 3}, d = {1, 2};
    vector<Ver> e = {{1, 2}}, f = {{1, 3}};
    vector<vector<int>> g = {{1}, {2}}, h = {{1}, {3}};
    vector<double> x = {1.5}, y = {1.25};
    Shape s{3}; vector<Shape *> ps; ps.push_back(&s);
    cout << (a < b) << (b < a) << (c < d) << (d < c) << (e < f) << (f < e) << (g < h) << (h < g) << (x < y) << (y < x) << "\n";
    cout << (a[0] < a[1]) << (c == d) << (c != d) << ps[0]->n << "\n";
    return 0;
}
