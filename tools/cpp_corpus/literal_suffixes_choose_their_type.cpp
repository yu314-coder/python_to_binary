// `10L` is a long and `10LL` a long long: each chooses its own overload and its own template copy
#include <cstdio>
#include <iostream>
#include <string>
const char *kind(int) { return "int"; }
const char *kind(long) { return "long"; }
const char *kind(long long) { return "long long"; }
const char *kind(unsigned) { return "unsigned"; }
const char *kind(unsigned long) { return "unsigned long"; }
const char *kind(unsigned long long) { return "unsigned long long"; }
template <class T> int calls = 0;
template <class T> T twice(T v) { calls<T>++; return v + v; }
int main() {
    printf("%s %s %s %s %s %s\n", kind(1), kind(1L), kind(1LL), kind(1u), kind(1UL), kind(1ull));
    printf("%s %s %s\n", kind(0x10L), kind(0x10LL), kind(0b11uL));
    twice(1); twice(2L); twice(3L); twice(4LL);
    printf("%d %d %d\n", calls<int>, calls<long>, calls<long long>);
    auto a = 7L; auto b = 7LL;
    std::cout << a + b << " " << std::to_string(5L) << " " << std::to_string(6LL) << " " << sizeof(twice(1L)) << "\n";
    return 0;
}
