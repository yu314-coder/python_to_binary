// `"a" + v[1]` on a vector of strings.
#include <iostream>
#include <string>
#include <vector>
#include <map>
using namespace std;
struct B { string n = "bn"; virtual ~B() {} virtual string name() const { return "base"; } string tag() const { return "tag"; } };
string f() { return "eff"; }

int main() { vector<string> v = {"p", "q"}; string a = "a" + v[1]; cout << a << "\n"; return 0; }
