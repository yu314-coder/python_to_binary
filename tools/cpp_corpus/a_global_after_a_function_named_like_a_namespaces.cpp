// An object the file declares after a function, named like one in a namespace
#include <iostream>
namespace a { int count = 1; }
void touch() { a::count = 7; }
int count = 5;
int main() { touch(); std::cout << count << " " << a::count << "\n"; return 0; }
