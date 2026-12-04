// A template called with true and false is copied for bool
#include <cstdio>
template <typename T> int width(T) { return (int)sizeof(T); }
template <typename T> void show(T v) { printf("%d ", (int)v); }
int main() {
    bool flag = false;
    printf("%d %d %d %d\n", width(true), width(false), width(flag), width(1));
    show(true); show(2.5); printf("\n");
    return 0;
}
