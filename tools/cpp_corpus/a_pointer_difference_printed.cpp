// end - arr in a stream is a count, and auto n = end - arr; a long.
#include <iostream>
using namespace std;
struct V { int x; V &operator++() { ++x; return *this; } V operator++(int) { V old = *this; ++x; return old; } };
int main() {
    int arr[5] = {1, 2, 3, 4, 5};
    int *end = arr + 5;
    cout << (end - arr) << " " << end - (arr + 2) << "\n";
    auto n = end - arr;
    cout << n * 2 << " " << sizeof(n) << "\n";
    V a{1};
    V old = a++;
    ++a;
    cout << old.x << a.x << "\n";
}
