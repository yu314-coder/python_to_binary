// Three files that each keep a `static helper` to themselves, and two a `label` and a `count`.
#include <iostream>
#include <string>
int area(int w, int h);
std::string third();
static int helper(int x) { return x + 1; }
static std::string label(int n) { return "main" + std::to_string(n); }
static int count = 10;
int main() { count += helper(1); std::cout << label(count) << " " << area(2, 3) << " " << third() << "\n"; return 0; }
