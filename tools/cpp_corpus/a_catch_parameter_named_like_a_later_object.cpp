// catch (int v) ahead of vector<int> v: the handler's v is its own.
#include <iostream>
#include <vector>
#include <stdexcept>
using namespace std;
int main() {
    for (int i = 0; i < 2; i++) {
        try { if (i) throw 7; throw runtime_error("r"); }
        catch (int v) { cout << "int " << v << "\n"; }
        catch (const exception &e) { cout << e.what() << "\n"; }
    }
    vector<int> v(3);
    cout << v.size() << "\n";
}
