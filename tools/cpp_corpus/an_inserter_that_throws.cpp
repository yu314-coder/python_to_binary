// An `operator<<` of the program's own that leaves with an exception: the chain stops there and the handler runs.
#include <iostream>
#include <sstream>
#include <vector>
#include <string>
#include <stdexcept>
using namespace std;
struct Box { vector<int> v; int get(int i) const { return v.at(i); } };
ostream &operator<<(ostream &os, const Box &b) {
    return os << "[" << b.get(0) << "," << b.get(1) << "]";
}
int loud(int k) { cout << "<" << k << ">"; if (k < 0) throw invalid_argument("neg"); return k; }
int main() {
    Box b; b.v.push_back(4); b.v.push_back(5);
    cout << "box " << b << " end\n";
    Box c; c.v.push_back(1);
    try { cout << "short " << c << "\n"; } catch (const out_of_range &) { cout << "|range\n"; }
    ostringstream os;
    try { os << "x=" << loud(3) << " y=" << loud(-1) << " z"; } catch (const invalid_argument &e) { cout << "\n" << e.what() << " " << os.str() << "\n"; }
    int bits = 1;
    int r = bits << loud(2) << 1;
    cout << "\n" << r << " " << (1 << 3) << " " << loud(1) + loud(2) << "\n";
    cerr << "";
    return 0;
}
