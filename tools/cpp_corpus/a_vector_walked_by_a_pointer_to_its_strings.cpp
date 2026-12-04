// A const pointer into a vector's strings, moved, indexed twice and dereferenced.
#include <cstdio>
#include <string>
#include <vector>
static unsigned long longest(const std::string *first, const std::string *last) {
    unsigned long best = 0;
    for (const std::string *at = first; at != last; ++at) {
        if (at->size() > best) { best = at->size(); }
    }
    return best;
}
int main() {
    std::vector<std::string> words;
    words.push_back("a"); words.push_back("abcd"); words.push_back("ab");
    const std::string *p = &words[0];
    printf("%lu %c %s\n", longest(p, p + words.size()), p[1][2], (*(p + 2)).c_str());
    return 0;
}
