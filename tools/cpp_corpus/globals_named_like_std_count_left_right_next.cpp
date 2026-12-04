// Globals named count, left, right and next, beside std::count, std::left and the rest
#include <cstdio>
#include <algorithm>
#include <iostream>
#include <vector>
int count = 0;
int left = 3, right = 9;
int next[4] = {1, 2, 3, 0};
int main() {
    std::vector<int> v = {3, 1, 3, 2};
    count = (int)std::count(v.begin(), v.end(), 3);
    std::sort(v.begin(), v.end());
    std::cout << std::left << count << " " << left << " " << right << " " << next[2] << " " << v[0] << v[3] << "\n";
    return 0;
}
