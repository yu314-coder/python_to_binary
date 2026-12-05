// `return {a, b};` from a function at file scope: an aggregate, a class with a constructor, a vector.
#include <iostream>
#include <string>
#include <vector>
using namespace std;
struct Vec2 { double x, y; };
struct Named { string name; int n; };
struct Built { int a; Built(int x, int y) : a(x + y) {} };
Vec2 mk(int k) { if (k < 0) return {0, 0}; return {k + 0.5, k * 2.0}; }
Named label(const string &s) { return {s + "!", (int)s.size()}; }
Built add(int x, int y) { return {x, y}; }
vector<int> three(int k) { return {k, k + 1, k + 2}; }
int main() {
    Vec2 a = mk(1), z = mk(-1); Named n = label("hi"); Built b = add(2, 3); vector<int> v = three(7);
    cout << a.x << a.y << z.x << " " << n.name << n.n << " " << b.a << " " << v[0] << v[2] << v.size() << "\n";
    return 0;
}
