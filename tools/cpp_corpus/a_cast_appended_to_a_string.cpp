// up += (char)toupper(c): the cast and what it casts are one operand.
#include <cctype>
#include <cstdio>
#include <string>
using namespace std;
int main() { string s = "hello World", up, low; int n = 65;
  for (char c : s) up += (char)toupper(c);
  for (char c : s) { low += (char)tolower((unsigned char)c); low += (char)(n + 1); }
  up += (char)n; up += (char)-(-66);
  string t = up + (char)33;
  printf("%s %s %s\n", up.c_str(), low.c_str(), t.c_str()); return 0; }
