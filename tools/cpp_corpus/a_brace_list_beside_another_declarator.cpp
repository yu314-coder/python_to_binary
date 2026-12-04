// A vector filled from a brace list beside a second declarator, copied into through an inserter.
#include <cstdio>
#include <algorithm>
#include <iterator>
#include <string>
#include <vector>
#include <cctype>
int main() { std::vector<std::string> names = {"a", "b"}, more; std::copy(names.begin(), names.end(), std::back_inserter(more));
  std::string s = "Hello", up; std::transform(s.begin(), s.end(), std::back_inserter(up), toupper);
  printf("%lu %s %s\n", more.size(), more[1].c_str(), up.c_str()); return 0; }
