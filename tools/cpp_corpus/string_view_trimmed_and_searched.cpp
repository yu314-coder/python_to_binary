// string_view: trimmed, split at =, compared, searched, shortened from both ends
#include <iostream>
#include <string>
#include <string_view>
std::string_view trim(std::string_view s) {
    unsigned long a = s.find_first_not_of(" \t");
    if (a == std::string_view::npos) return std::string_view();
    unsigned long b = s.find_last_not_of(" \t");
    return s.substr(a, b - a + 1);
}
int main() {
    std::string text = "  key = value  ";
    std::string_view v = text;
    std::string_view t = trim(v);
    unsigned long eq = t.find('=');
    std::string_view key = trim(t.substr(0, eq)), val = trim(t.substr(eq + 1));
    std::cout << "[" << key << "][" << val << "] " << key.size() << " " << (key < val) << " " << (key == "key") << "\n";
    std::string_view p = "a/b/c.txt";
    std::cout << p.rfind('/') << " " << p.substr(p.rfind('/') + 1) << " " << p.find("b/") << " " << p.find('z') << "\n";
    p.remove_prefix(2); p.remove_suffix(4);
    int n = 0; for (char c : p) { if (c == '/') n++; }
    std::cout << p << " " << n << " " << p.front() << p.back() << "\n";
    return 0;
}
