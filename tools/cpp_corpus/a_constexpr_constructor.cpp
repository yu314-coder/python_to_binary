// A constructor marked constexpr is a constructor, and an object built by one at file scope is an object.
#include <iostream>
using namespace std;
struct Version {
    int major, minor;
    constexpr Version(int a, int b) : major(a), minor(b) {}
    constexpr bool newer(const Version &o) const { return major > o.major || (major == o.major && minor > o.minor); }
};
constexpr Version current(2, 5);
int main() {
    Version old(1, 9);
    cout << current.newer(old) << old.newer(current) << current.major << "\n";
    return 0;
}
