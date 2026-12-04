// back_inserter on a vector of ints and of strings, and on a string, filled by copy and transform.
#include <cstdio>
#include <algorithm>
#include <iterator>
#include <string>
#include <vector>
#include <cctype>
int main() {
    std::vector<int> v = {1, 2, 3};
    std::vector<int> out;
    std::copy(v.begin(), v.end(), std::back_inserter(out));
    std::vector<std::string> names = {"a", "b"};
    std::vector<std::string> more;
    std::copy(names.begin(), names.end(), std::back_inserter(more));
    std::string s = "Hello", up;
    std::transform(s.begin(), s.end(), std::back_inserter(up), ::toupper);
    printf("%lu %d %lu %s %s\n", out.size(), out[2], more.size(), more[1].c_str(), up.c_str());
    return 0;
}
