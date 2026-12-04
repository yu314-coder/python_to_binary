// std::abs on double, float, long and int, and M_PI.
#include <cstdio>
#include <cmath>
#include <cstdlib>
int main() { double d = -2.5; float f = -1.25f; long l = -7; printf("%.2f %.2f %ld %d %.2f\n", std::abs(d), std::abs(f), std::abs(l), std::abs(-3), std::fabs(-4.5)); printf("%.3f %.3f\n", M_PI, std::sqrt(2.0f)); return 0; }
