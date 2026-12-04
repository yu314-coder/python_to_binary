// std::remove over a range and std::filesystem::remove of a path in one program: two names in C++, and two in the C.
#include <algorithm>
#include <filesystem>
#include <vector>
#include <cstdio>
int main() {
    std::vector<int> v = {1, 2, 3, 2, 4};
    v.erase(std::remove(v.begin(), v.end(), 2), v.end());
    namespace fs = std::filesystem;
    bool gone = fs::remove("/Volumes/D/tmp/survey3/clash/does_not_exist.txt");
    printf("%d %d %d\n", (int)v.size(), v[1], gone);
    return 0;
}
