// A union's members in a stream, in hex, with sizeof.
#include <iostream>
using namespace std;
union Bits { float f; unsigned u; unsigned char b[4]; };
int main() { Bits bits; bits.f = 1.0f; cout << hex << bits.u << dec << " " << (int)bits.b[3] << " " << sizeof(Bits) << "\n"; return 0; }
