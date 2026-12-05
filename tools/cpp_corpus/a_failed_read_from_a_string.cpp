// What a failed read stores: 0 where there was something that is not a number, nothing where the stream had already failed or ended.
#include <iostream>
#include <sstream>
#include <string>
using namespace std;
int main() {
    istringstream in("12 x 7");
    int a = -1, b = -1, c = -1; string w = "kept"; char ch = '?'; double d = 2.5;
    in >> a >> b >> c >> w >> ch >> d;
    cout << a << " " << b << " " << c << " " << w << " " << ch << " " << d << " " << in.fail() << "\n";
    istringstream done("5");
    int x = -1, y = -1; string z = "same";
    done >> x >> y;
    cout << x << " " << y << " " << done.fail() << "\n";
    done.clear();
    done >> z;
    cout << z << done.fail() << "\n";
    stringstream both; both << "3.5 word";
    double f = 0; int n = 9; string s;
    both >> f >> n;
    cout << f << " " << n << " " << both.fail() << "\n";
    both.clear(); both >> s; cout << s << "\n";
    int total = 0, v; istringstream nums("1 2 3 oops 4");
    while (nums >> v) total += v;
    cout << total << " " << v << "\n";
    string line = "untouched"; getline(nums, line); cout << line << "\n";
    return 0;
}
