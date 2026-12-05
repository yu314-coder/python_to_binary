// Virtual methods whose parameters are references - to a string, a vector, an int that is written to, a number bound from a literal.
#include <iostream>
#include <string>
#include <vector>
using namespace std;
struct Sink {
    virtual ~Sink() {}
    virtual void take(const string &s, int &count) const = 0;
    virtual string join(const vector<string> &parts, const string &sep) const { string out; for (size_t i = 0; i < parts.size(); ++i) { if (i) out += sep; out += parts[i]; } return out; }
    virtual void bump(int &n, const double &by) { n += (int)by; }
};
struct Loud : Sink {
    void take(const string &s, int &count) const override { cout << s << "! "; ++count; }
    string join(const vector<string> &parts, const string &sep) const override { return "<" + Sink::join(parts, sep) + ">"; }
};
int main() {
    Loud l; Sink &s = l; int n = 0; vector<string> v = {"a", "b", "c"};
    s.take("hey", n); s.take(v[1], n); s.bump(n, 2.9);
    cout << n << " " << s.join(v, "-") << "\n";
    return 0;
}
