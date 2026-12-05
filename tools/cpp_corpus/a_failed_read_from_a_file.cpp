// The same from a file: `>> n` at a word that is not a number fails and leaves the word to be read as one.
#include <fstream>
#include <iostream>
#include <string>
using namespace std;
int main() {
    { ofstream out("a_failed_read_probe.txt"); out << "12 x 7\n-3.5e1 +4 end\n"; }
    ifstream in("a_failed_read_probe.txt");
    int a = -1, b = -1, c = -1; string w = "kept";
    in >> a >> b >> c >> w;
    cout << a << " " << b << " " << c << " " << w << " " << in.fail() << "\n";
    in.clear();
    double d = 1; long l = 2; string word; int past = 99; char ch = '?';
    in >> word >> c >> d >> l >> word >> past >> ch;
    cout << word << " " << c << " " << d << " " << l << " " << past << " " << ch << " " << in.fail() << "\n";
    ifstream again("a_failed_read_probe.txt");
    int total = 0, v = 5;
    while (again >> v) total += v;
    cout << total << " " << v << "\n";
    return 0;
}
