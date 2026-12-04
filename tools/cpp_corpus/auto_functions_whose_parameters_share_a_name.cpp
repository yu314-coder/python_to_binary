// auto functions whose parameters share a name and differ in type
#include <iostream>
auto first(double v) { return v / 4; }
auto second(int v) { return v / 4; }
auto third(long long v) { return v << 33; }
int main() { std::cout << first(3) << " " << second(3) << " " << third(1) << "\n"; return 0; }
