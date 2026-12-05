// A read that fails leaves the stream failed and what it could not read where it was; clear() lets the next read try again.
#include <iostream>
#include <sstream>
#include <string>
using namespace std;
int main() {
    istringstream bad("12 x 7");
    int v1 = 0, v2 = -1; string word;
    bad >> v1 >> v2;
    cout << v1 << v2 << bad.fail() << "\n";
    bad.clear();
    bad >> word >> v2;
    cout << word << v2 << bad.fail() << bad.bad() << "\n";
    return 0;
}
