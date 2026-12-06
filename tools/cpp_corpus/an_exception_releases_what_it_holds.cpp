// A thrown object holding a counted member: every one thrown in a loop is taken apart, and the library's own are too.
#include <iostream>
#include <vector>
#include <string>
#include <stdexcept>
using namespace std;
struct Tracker {
    static int live;
    string tag;
    Tracker(const string &t) : tag(t) { ++live; }
    Tracker(const Tracker &o) : tag(o.tag) { ++live; }
    ~Tracker() { --live; }
};
int Tracker::live = 0;
struct Problem {
    Tracker t; int n;
    Problem(int k) : t("p"), n(k) {}
};
int work(int k) {
    Tracker local("w");
    if (k % 3 == 0) throw Problem(k);
    if (k % 3 == 1) throw out_of_range("r");
    return k;
}
int main() {
    int sum = 0;
    for (int k = 0; k < 9; ++k) {
        try { sum += work(k); }
        catch (const Problem &p) { sum += p.n * 100; }
        catch (const out_of_range &e) { sum += 1000; }
    }
    vector<int> v(3);
    try { v.at(9) = 1; } catch (const out_of_range &) { cout << "at\n"; }
    try { string s = "abc"; cout << s.substr(10) << "\n"; } catch (const exception &e) { cout << "substr\n"; }
    try { cout << stoi("zz") << "\n"; } catch (const invalid_argument &) { cout << "stoi\n"; }
    cout << sum << " live " << Tracker::live << "\n";
    return 0;
}
