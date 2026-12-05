// `(fresh ? "new " : "restock ") + sku` - either arm is a literal, and the string's + is still the one meant.
#include <iostream>
#include <string>
using namespace std;
void note(const string &s) { cout << s << "\n"; }
int main() {
    string sku = "bolt"; bool inserted = true;
    note((inserted ? "new " : "restock ") + sku);
    inserted = false;
    string t = (inserted ? "new " : "restock ") + sku + "!";
    cout << t << "\n";
    return 0;
}
