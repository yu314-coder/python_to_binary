// Functions answering std::optional with nullopt or a value; value_or; an optional emptied with nullopt.
#include <cstdio>
#include <optional>
#include <string>
static std::optional<int> half(int x) { if (x % 2) { return std::nullopt; } return x / 2; }
int main() {
    std::optional<int> a = half(8), b = half(3);
    std::optional<std::string> s;
    s = std::string("hi");
    printf("%d %d %d %d %s\n", (int)a.has_value(), *a, (int)b.has_value(), b.value_or(-1), s->c_str());
    b = std::nullopt;
    if (!b) { printf("empty\n"); }
    return 0;
}
