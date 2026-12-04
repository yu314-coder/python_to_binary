// `long (*)(void *, int)` and `int (**slot)(int)` are types, not casts - and `double(*it)` still is one
#include <cstdio>
static long add(void *, int n) { return n + 1; }
static int twice(int n) { return n * 2; }
static void install(int (**slot)(int), int (*with)(int)) { *slot = with; }
int main() {
    void *table[2] = {(void *)add, (void *)twice};
    long (*first)(void *, int) = (long (*)(void *, int))table[0];
    int (*second)(int) = (int (*)(int))table[1];
    int (*slot)(int) = 0;
    install(&slot, second);
    int values[3] = {3, 4, 5};
    int *it = values + 1;
    double half = double(*it) / 8;
    long widened = long(*(it + 1)) * 3;
    printf("%ld %d %d %.2f %ld\n", first(0, 41), second(5), slot(10), half, widened);
    return 0;
}
