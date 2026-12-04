// move(a) of one thing is the cast; a function of the program's own named move is its own.
#include <iostream>
#include <string>
#include <vector>
#include <utility>
using namespace std;
struct Sink { vector<string> kept; void take(string s) { kept.push_back(std::move(s)); } };
int main() {
    Sink sink;
    string a = "alpha", b = "beta";
    sink.take(move(a));
    sink.take(std::move(b));
    vector<string> all = move(sink.kept);
    cout << all.size() << all[0] << all[1] << "\n";
}
