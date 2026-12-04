// The right of `&&` and `||` is evaluated only when the left leaves it to decide - a string built from past the end of a list or through a null pointer never is.
#include <cstdio>
#include <map>
#include <string>
struct Item {
    std::string label;
    std::string name() const { printf("[name %s]", label.c_str()); return label; }
};
std::string tag(int i) { printf("[tag %d]", i); return i % 2 ? "odd" : "even"; }
bool comment(const std::string &s) { return s.size() > 0 && s.substr(0, 1) == "#"; }
bool blank(const std::string *s) { return s == nullptr || s->substr(0) == ""; }
// What `argc` and `argv` would be, where no build can fold them - and a
// Windows program is not handed its arguments at entry.
static int given = 1;
static const char *words[1] = {"py2bin"};
int main() {
    const char *none = nullptr;
    bool help = given > 5 && std::string(words[5]) == "--help";
    if (none != nullptr && std::string(none) == "x") printf("never\n");
    Item *p = nullptr;
    bool named = p && p->name() == "x";
    Item it{"x"};
    p = &it;
    bool again = p && p->name() == "x";
    std::map<std::string, std::string> m;
    m["k"] = "abc";
    auto found = m.find("zz");
    bool ab = found != m.end() && found->second.substr(0, 2) == "ab";
    bool either = given > 0 || tag(1) == "odd";
    bool neither = given < 0 || tag(2) == "even";
    bool many = given > 0 && tag(3) == "odd" && tag(4) == "odd" && tag(5) == "odd";
    std::string hash = "#x", plain = "y", empty = "";
    printf("\n%d %d %d %d %d %d %d\n", help, named, again, ab, either, neither, many);
    printf("%d %d %d %d %d\n", comment(hash), comment(plain), comment(empty), blank(nullptr), blank(&empty));
    return 0;
}
