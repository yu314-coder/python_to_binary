// A string_view parameter walked character by character, and substr
#include <iostream>
#include <string_view>
#include <string>
int count_vowels(std::string_view s) { int n = 0; for (char c : s) if (std::string_view("aeiou").find(c) != std::string_view::npos) n++; return n; }
int main() { std::string w = "education"; std::string_view v = w; std::cout << count_vowels(v) << " " << v.substr(2, 3) << " " << v.size() << "\n"; return 0; }
