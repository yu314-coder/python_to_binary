// Functional casts - int(3.7), double(5), long(a) - and one inside a template
#include <cstdio>
template<typename T> T make(double v) { T made = T(v); return made; }
int main() {
    int a = int(3.7);
    double d = double(5) / 2;
    long l = long(a) * 3;
    unsigned char c = (unsigned char)(300);
    printf("%d %g %ld %d %d %g\n", a, d, l, c, make<int>(9.9), make<double>(1.5));
    return 0;
}
