// A lambda's string pushed into a vector, and transform into a vector of strings walked by const auto &.
#include <iostream>
#include <string>
#include <vector>
#include <algorithm>
int main() {
    auto label = [](int i) { return "item" + std::to_string(i); };
    std::vector<std::string> v;
    for (int i = 0; i < 3; i++) v.push_back(label(i));
    std::vector<int> nums = {4, 5, 6};
    std::vector<std::string> out(nums.size());
    std::transform(nums.begin(), nums.end(), out.begin(), [](int x) { return std::to_string(x * x); });
    for (const auto &s : v) std::cout << s << " ";
    for (const auto &s : out) std::cout << s << " ";
    std::cout << "\n";
    return 0;
}
