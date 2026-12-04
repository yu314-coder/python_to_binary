// sqrt to tgamma, INFINITY, NAN and the classifications, against the platform's own libm.
#include <cstdio>
#include <cmath>
#include <cstdlib>
int main() {
    double x = 2.0, y = -3.7;
    printf("%.4f %.4f %.4f %.4f %.4f\n", std::sqrt(x), std::fabs(y), std::floor(y), std::ceil(y), std::fmod(7.5, 2.0));
    printf("%.4f %.4f %.4f %.4f\n", std::atan2(1.0, 1.0), std::hypot(3.0, 4.0), std::round(2.5), std::trunc(y));
    printf("%.4f %.4f %.4f %.4f %.4f\n", std::exp(1.0), std::log(10.0), std::log10(1000.0), std::log2(8.0), std::cbrt(27.0));
    printf("%.4f %.4f %.4f %.4f\n", std::asin(1.0), std::acos(0.0), std::atan(1.0), std::tanh(0.5));
    double inf = INFINITY, nan = NAN;
    printf("%d %d %d %d\n", (int)std::isnan(nan), (int)std::isinf(inf), (int)std::isfinite(x), (int)(HUGE_VAL > 1e308));
    printf("%d %ld %.1f %.1f\n", std::abs(-4), std::labs(-5L), std::fmax(1.0, 2.0), std::fmin(1.0, 2.0));
    return 0;
}
