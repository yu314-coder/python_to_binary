// a variable template that is assigned: one object for each set of arguments
#include <cstdio>
template <class T> T total = T(0);
template <class T> int count_of = 0;
template <class T, int N> T scaled = T(N) * 2;
template <class T> void add(T v) { total<T> += v; count_of<T>++; }
int main() {
    add(3); add(4); add(1.5); add(2.5); add(10L);
    total<int> += 100;
    scaled<double, 3> += 0.5;
    printf("%d %d %.1f %d %ld %d\n", total<int>, count_of<int>, total<double>, count_of<double>, total<long>, count_of<long>);
    printf("%.1f %d %d\n", scaled<double, 3>, scaled<int, 4>, scaled<int, 5>);
    return 0;
}
