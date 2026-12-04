// A vector built from a range: char pointers into strings, a set's iterators, an array, another vector, ints into doubles
#include <iostream>
#include <set>
#include <string>
#include <vector>
int main() {
    const char *raw[3] = {"one", "two", "three"};
    std::vector<std::string> words(raw, raw + 3);
    std::set<int> s = {5, 1, 3};
    std::vector<int> sorted(s.begin(), s.end());
    int xs[4] = {4, 3, 2, 1};
    std::vector<int> copy(xs, xs + 4);
    std::vector<double> widened(copy.begin(), copy.end());
    std::vector<std::string> again(words.begin() + 1, words.end());
    for (const auto &w : words) std::cout << w << " ";
    for (int v : sorted) std::cout << v << " ";
    for (double d : widened) std::cout << d / 2 << " ";
    for (const auto &w : again) std::cout << w << " ";
    std::cout << words.size() + sorted.size() + again.size() << "\n";
    return 0;
}
