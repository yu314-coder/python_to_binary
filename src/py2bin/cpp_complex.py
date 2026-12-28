"""<complex>: the class, and what is asked of two of them.

The class is a template and its own operators are members. What has a plain
number on the left, and what is a function's name - `abs`, `polar`, `exp` -
is written once for `double` and once for `float`, because a name C has a
function of as well is told apart by what it is handed and a template's is
not.
"""

from __future__ import annotations

_CLASS = r"""
#include <cmath>
#include <sstream>
namespace std {
template<class T> class complex {
public:
    T __re, __im;
    complex(T __r = 0, T __i = 0) : __re(__r), __im(__i) {}
    T real() const { return __re; }
    T imag() const { return __im; }
    void real(T __v) { __re = __v; }
    void imag(T __v) { __im = __v; }
    complex &operator+=(const complex &__o) { __re += __o.__re; __im += __o.__im; return *this; }
    complex &operator-=(const complex &__o) { __re -= __o.__re; __im -= __o.__im; return *this; }
    complex &operator*=(const complex &__o) { *this = *this * __o; return *this; }
    complex &operator/=(const complex &__o) { *this = *this / __o; return *this; }
    complex &operator+=(T __v) { __re += __v; return *this; }
    complex &operator-=(T __v) { __re -= __v; return *this; }
    complex &operator*=(T __v) { __re *= __v; __im *= __v; return *this; }
    complex &operator/=(T __v) { __re /= __v; __im /= __v; return *this; }
    complex operator+(const complex &__o) const { return complex(__re + __o.__re, __im + __o.__im); }
    complex operator-(const complex &__o) const { return complex(__re - __o.__re, __im - __o.__im); }
    complex operator*(const complex &__o) const {
        return complex(__re * __o.__re - __im * __o.__im, __re * __o.__im + __im * __o.__re);
    }
    complex operator/(const complex &__o) const {
        /* By the larger part first, so the squares cannot overflow. */
        T __a = __o.__re < 0 ? -__o.__re : __o.__re;
        T __b = __o.__im < 0 ? -__o.__im : __o.__im;
        if (__a >= __b) {
            T __k = __o.__im / __o.__re;
            T __d = __o.__re + __o.__im * __k;
            return complex((__re + __im * __k) / __d, (__im - __re * __k) / __d);
        }
        T __k = __o.__re / __o.__im;
        T __d = __o.__re * __k + __o.__im;
        return complex((__re * __k + __im) / __d, (__im * __k - __re) / __d);
    }
    complex operator+(T __v) const { return complex(__re + __v, __im); }
    complex operator-(T __v) const { return complex(__re - __v, __im); }
    complex operator*(T __v) const { return complex(__re * __v, __im * __v); }
    complex operator/(T __v) const { return complex(__re / __v, __im / __v); }
    complex operator-() const { return complex(-__re, -__im); }
    complex operator+() const { return complex(__re, __im); }
    bool operator==(const complex &__o) const { return __re == __o.__re && __im == __o.__im; }
    bool operator!=(const complex &__o) const { return __re != __o.__re || __im != __o.__im; }
    bool operator==(T __v) const { return __re == __v && __im == 0; }
    bool operator!=(T __v) const { return __re != __v || __im != 0; }
};
"""

_ASKED = r"""
inline complex<$> operator+($ __v, const complex<$> &__o) { return complex<$>(__v + __o.__re, __o.__im); }
inline complex<$> operator-($ __v, const complex<$> &__o) { return complex<$>(__v - __o.__re, -__o.__im); }
inline complex<$> operator*($ __v, const complex<$> &__o) { return complex<$>(__v * __o.__re, __v * __o.__im); }
inline complex<$> operator/($ __v, const complex<$> &__o) { return complex<$>(__v, 0) / __o; }
inline $ real(const complex<$> &__o) { return __o.__re; }
inline $ imag(const complex<$> &__o) { return __o.__im; }
inline $ norm(const complex<$> &__o) { return __o.__re * __o.__re + __o.__im * __o.__im; }
inline $ abs(const complex<$> &__o) { return ($)hypot((double)__o.__re, (double)__o.__im); }
inline $ arg(const complex<$> &__o) { return ($)atan2((double)__o.__im, (double)__o.__re); }
inline complex<$> conj(const complex<$> &__o) { return complex<$>(__o.__re, -__o.__im); }
inline complex<$> exp(const complex<$> &__o) {
    double __n = (double)__o.__re;
    double __e = exp(__n);
    if (__o.__im == 0) { return complex<$>(($)__e, __o.__im); }
    return complex<$>(($)(__e * cos((double)__o.__im)), ($)(__e * sin((double)__o.__im)));
}
inline complex<$> log(const complex<$> &__o) {
    double __m = hypot((double)__o.__re, (double)__o.__im);
    return complex<$>(($)log(__m), ($)atan2((double)__o.__im, (double)__o.__re));
}
inline complex<$> sqrt(const complex<$> &__o) {
    double __m = hypot((double)__o.__re, (double)__o.__im);
    double __r = sqrt(__m);
    double __t = atan2((double)__o.__im, (double)__o.__re) / 2;
    return complex<$>(($)(__r * cos(__t)), ($)(__r * sin(__t)));
}
inline complex<$> sin(const complex<$> &__o) {
    double __a = (double)__o.__re; double __b = (double)__o.__im;
    return complex<$>(($)(sin(__a) * cosh(__b)), ($)(cos(__a) * sinh(__b)));
}
inline complex<$> cos(const complex<$> &__o) {
    double __a = (double)__o.__re; double __b = (double)__o.__im;
    return complex<$>(($)(cos(__a) * cosh(__b)), ($)(-sin(__a) * sinh(__b)));
}
inline complex<$> pow(const complex<$> &__o, const complex<$> &__p) {
    if (__o.__re == 0 && __o.__im == 0) { return complex<$>(__p.__re == 0 && __p.__im == 0 ? 1 : 0, 0); }
    double __m = hypot((double)__o.__re, (double)__o.__im);
    double __l = log(__m);
    double __t = atan2((double)__o.__im, (double)__o.__re);
    double __n = (double)__p.__re * __l - (double)__p.__im * __t;
    double __e = exp(__n);
    double __w = (double)__p.__re * __t + (double)__p.__im * __l;
    return complex<$>(($)(__e * cos(__w)), ($)(__e * sin(__w)));
}
inline complex<$> pow(const complex<$> &__o, $ __p) { return pow(__o, complex<$>(__p, 0)); }
inline ostream &operator<<(ostream &__sink, const complex<$> &__o) {
    /* As one text, so that a width is the whole of it. */
    ostringstream __s; __s.flags(__sink.flags()); __s.precision(__sink.precision());
    __s << "(" << __o.__re << "," << __o.__im << ")"; string __t = __s.str(); __sink << __t; return __sink;
}
"""

_POLAR = r"""
inline complex<double> polar(double __r, double __t = 0) {
    return complex<double>(__r * cos(__t), __r * sin(__t));
}
}
"""


def header() -> str:
    return _CLASS + _ASKED.replace("$", "double") + _ASKED.replace("$", "float") + _POLAR
