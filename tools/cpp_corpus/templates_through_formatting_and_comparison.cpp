// Templates instantiated for several types that print through iomanip, compare, and test truth.
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>
template <typename T> void framed(const T &x) { std::cout << "[" << std::setw(6) << x << "]"; }
template <typename T> T biggest(const std::vector<T> &v) { T best = v[0]; for (const T &x : v) if (best < x) best = x; return best; }
template <typename T> bool positive(const T &x) { return x > T(); }
template <typename T> void both(const T &a, const T &b) { std::cout << (a < b) << (a == b) << " "; }
int main() {
    framed(42); framed(3.25); framed(std::string("ab")); framed('q'); std::cout << "\n";
    std::vector<int> vi = {3, 9, 2}; std::vector<double> vd = {1.5, -2.0}; std::vector<std::string> vs = {"b", "c", "a"};
    std::cout << biggest(vi) << " " << biggest(vd) << " " << biggest(vs) << "\n";
    std::cout << positive(5) << positive(-1.5) << positive(0L) << "\n";
    both(1, 2); both(2.5, 2.5); both(std::string("x"), std::string("w")); std::cout << "\n";
    std::cout << std::fixed << std::setprecision(2); framed(1.0 / 3); framed(7); std::cout << "\n";
    return 0;
}
