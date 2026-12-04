// An array of a class that has operator[]: the array's subscript is C's, the element's is the class's.
#include <cstdio>
struct V {
    int x;
    V operator+(const V &o) const { V r; r.x = x + o.x; return r; }
    bool operator<(const V &o) const { return x < o.x; }
    int operator[](int k) const { return x * 10 + k; }
};
int main() {
    V arr[3];
    arr[0].x = 5; arr[1].x = 7; arr[2].x = 9;
    V *p = arr;
    V *q = p + 2;
    V sum = p[0] + p[1];
    printf("%d %d %d %d %ld\n", sum.x, (int)(p < q), (int)(p[2] < p[1]), p[1][3], (long)(q - p));
    V &ref = arr[1];
    printf("%d %d\n", ref[2], (int)(ref < arr[2]));
    return 0;
}
