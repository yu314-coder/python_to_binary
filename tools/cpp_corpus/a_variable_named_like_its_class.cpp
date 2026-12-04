// A variable named like its class - `path path` - declared after a loop's
// `continue` that a condition building objects comes before.
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <string>
#include <vector>
int main() {
    std::vector<std::string> names = {"a", ".", "b", ""};
    for (const std::string &n : names) {
        const std::filesystem::path safeName = std::filesystem::path(n).filename();
        double size = 3;
        if (safeName.empty() || safeName == L"." || size < 0 || std::floor(size) != size) {
            continue;
        }
        const std::filesystem::path dir("/tmp");
        const std::filesystem::path path = dir / safeName;
        printf("%s\n", path.string().c_str());
    }
    return 0;
}
