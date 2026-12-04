// Templates relaying to overloads, doubling, measuring vectors and comparing
#include <cstdio>
#include <string>
#include <vector>
void show(int v) { printf("int %d\n", v); }
void show(double v) { printf("double %g\n", v); }
void show(const std::string &v) { printf("string %s\n", v.c_str()); }
template <typename T> void relay(const T &x) { show(x); }
template <typename T> T twice(const T &x) { return x + x; }
template <typename T> std::size_t length_of(const std::vector<T> &v) { return v.size(); }
template <typename T> bool less_than(const T &a, const T &b) { return a < b; }
int main() {
    relay(3); relay(2.5); relay(std::string("s"));
    printf("%d %g %s\n", twice(4), twice(1.25), twice(std::string("ab")).c_str());
    std::vector<double> d = {1.5, 2.5}; std::vector<std::string> w = {"x"};
    printf("%zu %zu %d %d %d\n", length_of(d), length_of(w), (int)less_than(2.5, 2.25), (int)less_than(std::string("a"), std::string("b")), (int)less_than('a', 'b'));
    return 0;
}
