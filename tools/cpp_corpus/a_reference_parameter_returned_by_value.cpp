// `string same(const string &s) const { return s; }` - a method answering a copy of what it was handed.
#include <iostream>
#include <string>
using namespace std;
struct P { string id(const string &s) const { return s; } string twice(const string &s) { string t = s; return t + s; } };
struct V { virtual ~V() {} virtual string id(const string &s) const { return s; } virtual string keep(const string &s) { return s; } };
int main() { P p; V v; string k = "ab"; cout << p.id(k) << p.twice(k) << v.id(k) << v.keep(k) << "\n"; return 0; }
