// Logarithms, roots, inverse trigonometry, erf and gamma printed to seventeen digits.
#include <cstdio>
#include <cmath>
int main() { double xs[] = {0.1, 0.7, 1.3, 2.9, 17.5}; for (double x : xs) { printf("%.17g %.17g %.17g %.17g %.17g %.17g\n", std::log10(x), std::cbrt(x), std::asin(x / 20), std::tanh(x), std::erf(x), std::tgamma(x)); } printf("%g %g %d %d\n", INFINITY, -HUGE_VAL, (int)std::signbit(-0.0), (int)std::isnan(NAN)); printf("%f\n", NAN); return 0; }
