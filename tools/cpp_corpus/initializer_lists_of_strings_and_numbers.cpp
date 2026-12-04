// initializer_list of strings to a constructor written with = and with braces, of ints to a method, of doubles to a function, and an empty one.
#include <cstdio>
#include <initializer_list>
#include <string>
#include <vector>
#include <algorithm>
struct Names {
    std::vector<std::string> all;
    Names(std::initializer_list<std::string> given) { for (const std::string &s : given) { all.push_back(s); } }
    void add(std::initializer_list<int> lengths) { for (int n : lengths) { all.push_back(std::string(n, '*')); } }
};
static double mean(std::initializer_list<double> xs) { double t = 0; for (double x : xs) { t += x; } return xs.size() ? t / xs.size() : 0; }
int main() {
    Names n = {"ann", "bo"};
    n.add({3, 1});
    Names m{"x"};
    printf("%lu %s %s %lu %.2f %.2f\n", n.all.size(), n.all[1].c_str(), n.all[2].c_str(), m.all.size(), mean({1.0, 2.0, 4.5}), mean({}));
    return 0;
}
