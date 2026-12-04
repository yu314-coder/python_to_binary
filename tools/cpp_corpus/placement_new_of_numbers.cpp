// Placement new of an int, a double and a value-initialised int into raw storage
#include <cstdio>
#include <cstdlib>
#include <new>
int main() {
    void *room = malloc(16);
    int *a = new (room) int(5);
    printf("%d\n", *a + 1);
    double *d = new ((char *)room + 8) double(2.5);
    printf("%g\n", *d);
    int *z = new (room) int();
    printf("%d\n", *z);
    free(room);
    return 0;
}
