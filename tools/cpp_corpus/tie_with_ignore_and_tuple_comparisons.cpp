// tie with ignore, tie unpacking a tuple a function answers, and tuples compared
#include <cstdio>
#include <string>
#include <tuple>
#include <utility>
#include <vector>
#include <algorithm>
struct Row { std::string name; int age; double score; };
std::tuple<int, std::string, double> parts() { return std::make_tuple(7, std::string("seven"), 7.5); }
int main() {
    std::vector<Row> rows = {{"b", 30, 1.5}, {"a", 30, 2.5}, {"c", 20, 0.5}, {"a", 25, 9.0}};
    std::sort(rows.begin(), rows.end(), [](const Row &x, const Row &y) { return std::tie(x.age, x.name) < std::tie(y.age, y.name); });
    for (const Row &r : rows) printf("%s%d ", r.name.c_str(), r.age);
    int n; std::string word; double d;
    std::tie(n, word, d) = parts();
    int lo, hi; std::tie(lo, std::ignore) = std::make_pair(3, 4);
    std::tie(lo, hi) = std::make_pair(5, 6);
    std::tuple<int, int, int> a(1, 2, 3), b(1, 3, 0);
    printf("| %d %s %g %d %d | %d %d %d %d\n", n, word.c_str(), d, lo, hi, (int)(a < b), (int)(a == b), (int)(std::tie(lo, hi) == std::tie(lo, hi)), (int)(a >= b));
    return 0;
}
