// std::copy and std::transform writing through back_inserter, and transform with a function from <cctype>.
#include <cstdio>
#include <algorithm>
#include <iterator>
#include <string>
#include <vector>
#include <cctype>
static int twice(int x) { return x * 2; }
int main() {
    std::vector<int> v = {1, 2, 3};
    std::vector<int> out;
    std::copy(v.begin(), v.end(), std::back_inserter(out));
    std::vector<int> doubled;
    std::transform(v.begin(), v.end(), std::back_inserter(doubled), twice);
    std::string s = "Hello", up = s;
    std::transform(s.begin(), s.end(), up.begin(), toupper);
    printf("%lu %d %d %s\n", out.size(), out[2], doubled[1], up.c_str());
    return 0;
}
