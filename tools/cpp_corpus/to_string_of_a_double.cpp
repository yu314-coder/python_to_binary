// to_string(3.5) beside to_string(42): the double has six places, as printf's %f.
#include <iostream>
#include <string>
using namespace std;
int main() { string n = to_string(42) + to_string(3.5); cout << n << "\n"; return 0; }
