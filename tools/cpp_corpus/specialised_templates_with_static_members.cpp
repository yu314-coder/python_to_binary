// A traits template with full specialisations holding static constants and static functions.
#include <cstdio>
#include <climits>
#include <cfloat>
template <typename T> class lim { public: static const bool is_specialized = false; static T max() { return T(); } };
template <> class lim<int> { public: static const bool is_specialized = true; static const int digits = 31; static int max() { return INT_MAX; } static int min() { return INT_MIN; } };
template <> class lim<double> { public: static const bool is_specialized = true; static const int digits = DBL_MANT_DIG; static double max() { return DBL_MAX; } static double epsilon() { return DBL_EPSILON; } };
template <typename T> T biggest() { return lim<T>::max(); }
int main() {
    printf("%d %d %d %d %g %g %d %d\n", lim<int>::max(), lim<int>::min(), lim<int>::digits, lim<double>::digits, lim<double>::epsilon(), biggest<double>(), (int)lim<int>::is_specialized, (int)lim<char>::is_specialized);
    return 0;
}
