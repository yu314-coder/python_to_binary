// bits.u on a union: a member of a union has the type it was declared with.
#include <iostream>
using namespace std;
union Bits { float f; unsigned u; };
int main() { Bits bits; bits.f = 1.0f; cout << bits.u << "\n"; return 0; }
