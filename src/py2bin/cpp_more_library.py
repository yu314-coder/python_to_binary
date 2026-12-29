"""Library functions a program names that the headers here do not hold.

Asked only of a program that was turned away as it was written; see
`cpp_second_reading`. What the text calls and nothing in it defines is put in
front of the first thing that calls it, so a program that needs none of these
is given none.

Each works over any iterator: a pointer, which is what a vector's is, or a
class with `*`, `++` and `!=`. One that compares comes twice, with `<` and
with what the program gives in its place.
"""

from __future__ import annotations

import re

_BACK = r"""
template<typename __T>
class __back_walk {
public:
    __T *__at;
    typedef __T value_type;
    __back_walk(__T *__from) { __at = __from; }
    __T &operator*() const { return *(__at - 1); }
    __T *operator->() const { return __at - 1; }
    __T &operator[](long __n) const { return *(__at - 1 - __n); }
    __back_walk<__T> &operator++() { __at = __at - 1; return *this; }
    __back_walk<__T> &operator--() { __at = __at + 1; return *this; }
    __back_walk<__T> operator++(int) { __back_walk<__T> __was(__at); __at = __at - 1; return __was; }
    __back_walk<__T> operator--(int) { __back_walk<__T> __was(__at); __at = __at + 1; return __was; }
    __back_walk<__T> operator+(long __n) const { __back_walk<__T> __w(__at - __n); return __w; }
    __back_walk<__T> &operator+=(long __n) { __at = __at - __n; return *this; }
    __back_walk<__T> &operator-=(long __n) { __at = __at + __n; return *this; }
    long operator-(const __back_walk<__T> &__o) const { return (long)(__o.__at - __at); }
    bool operator==(const __back_walk<__T> &__o) const { return __at == __o.__at; }
    bool operator!=(const __back_walk<__T> &__o) const { return __at != __o.__at; }
    bool operator<(const __back_walk<__T> &__o) const { return __at > __o.__at; }
    __T *base() const { return __at; }
};
template<typename __T>
__back_walk<__T> make_reverse_iterator(__T *__from) { __back_walk<__T> __w(__from); return __w; }
"""

#: Sorted as it is read from its end: the least last.
_SORTED_BACK = r"""
template<typename __T>
void __sort_back(__T *__e, __T *__a) { stable_sort(__a, __e); reverse(__a, __e); }
template<typename __T, typename __L>
void __sort_back(__T *__e, __T *__a, __L __less) { stable_sort(__a, __e, __less); reverse(__a, __e); }
"""

_COLLECTED = r"""
template<typename __C, typename __It>
__C __collected(__C *__none, __It __a, __It __b) {
    __C __c;
    while (__a != __b) { __c.push_back(*__a); ++__a; }
    return __c;
}
"""

_INSERTERS = r"""
template<typename __C>
class insert_iterator {
public:
    __C *__held;
    insert_iterator(__C &__c) { __held = &__c; }
    insert_iterator<__C> &operator=(const typename __C::value_type &__v) { __held->insert(__v); return *this; }
    insert_iterator<__C> &operator*() { return *this; }
    insert_iterator<__C> &operator++() { return *this; }
};
template<typename __C>
insert_iterator<__C> __inserter(__C &__c) { return insert_iterator<__C>(__c); }
"""

_FRONT_INSERTER = r"""
template<typename __C>
class front_insert_iterator {
public:
    __C *__held;
    front_insert_iterator(__C &__c) { __held = &__c; }
    front_insert_iterator<__C> &operator=(const typename __C::value_type &__v) { __held->push_front(__v); return *this; }
    front_insert_iterator<__C> &operator*() { return *this; }
    front_insert_iterator<__C> &operator++() { return *this; }
};
template<typename __C>
front_insert_iterator<__C> front_inserter(__C &__c) { return front_insert_iterator<__C>(__c); }
"""

_OSTREAM_ITERATOR = r"""
template<typename __T>
class ostream_iterator {
public:
    ostream *__out;
    const char *__between;
    ostream_iterator(ostream &__o) { __out = &__o; __between = ""; }
    ostream_iterator(ostream &__o, const char *__b) { __out = &__o; __between = __b; }
    ostream_iterator<__T> &operator=(const __T &__v) { *__out << __v; *__out << __between; return *this; }
    ostream_iterator<__T> &operator*() { return *this; }
    ostream_iterator<__T> &operator++() { return *this; }
};
"""

#: Reads as it is made and as it is stepped; done where a read has failed.
_ISTREAM_ITERATOR = r"""
template<typename __T>
class istream_iterator {
public:
    istream *__in;
    __T __read;
    istream_iterator() { __in = 0; }
    istream_iterator(istream &__i) { __in = &__i; ++*this; }
    const __T &operator*() const { return __read; }
    istream_iterator<__T> &operator++() {
        if (__in != 0) { *__in >> __read; if (__in->fail()) { __in = 0; } }
        return *this;
    }
    bool operator==(const istream_iterator<__T> &__o) const { return __in == __o.__in; }
    bool operator!=(const istream_iterator<__T> &__o) const { return __in != __o.__in; }
};
"""

#: name: what defines it. `@LT(a, b)@` is `a < b`, or `__less(a, b)`.
_ALGORITHMS = {
    "set_intersection": r"""
template<typename __A, typename __B, typename __O@C@>
__O set_intersection(__A __a, __A __ea, __B __b, __B __eb, __O __o@P@) {
    while (__a != __ea && __b != __eb) {
        if (@LT(*__a, *__b)@) { ++__a; }
        else if (@LT(*__b, *__a)@) { ++__b; }
        else { *__o = *__a; ++__o; ++__a; ++__b; }
    }
    return __o;
}
""",
    "set_difference": r"""
template<typename __A, typename __B, typename __O@C@>
__O set_difference(__A __a, __A __ea, __B __b, __B __eb, __O __o@P@) {
    while (__a != __ea) {
        if (__b == __eb || @LT(*__a, *__b)@) { *__o = *__a; ++__o; ++__a; }
        else { if (!(@LT(*__b, *__a)@)) { ++__a; } ++__b; }
    }
    return __o;
}
""",
    "set_symmetric_difference": r"""
template<typename __A, typename __B, typename __O@C@>
__O set_symmetric_difference(__A __a, __A __ea, __B __b, __B __eb, __O __o@P@) {
    while (__a != __ea && __b != __eb) {
        if (@LT(*__a, *__b)@) { *__o = *__a; ++__o; ++__a; }
        else if (@LT(*__b, *__a)@) { *__o = *__b; ++__o; ++__b; }
        else { ++__a; ++__b; }
    }
    while (__a != __ea) { *__o = *__a; ++__o; ++__a; }
    while (__b != __eb) { *__o = *__b; ++__o; ++__b; }
    return __o;
}
""",
    "set_union": r"""
template<typename __A, typename __B, typename __O@C@>
__O set_union(__A __a, __A __ea, __B __b, __B __eb, __O __o@P@) {
    while (__a != __ea && __b != __eb) {
        if (@LT(*__b, *__a)@) { *__o = *__b; ++__b; }
        else { if (!(@LT(*__a, *__b)@)) { ++__b; } *__o = *__a; ++__a; }
        ++__o;
    }
    while (__a != __ea) { *__o = *__a; ++__o; ++__a; }
    while (__b != __eb) { *__o = *__b; ++__o; ++__b; }
    return __o;
}
""",
    "merge": r"""
template<typename __A, typename __B, typename __O@C@>
__O merge(__A __a, __A __ea, __B __b, __B __eb, __O __o@P@) {
    while (__a != __ea && __b != __eb) {
        if (@LT(*__b, *__a)@) { *__o = *__b; ++__b; } else { *__o = *__a; ++__a; }
        ++__o;
    }
    while (__a != __ea) { *__o = *__a; ++__o; ++__a; }
    while (__b != __eb) { *__o = *__b; ++__o; ++__b; }
    return __o;
}
""",
    "includes": r"""
template<typename __A, typename __B@C@>
bool includes(__A __a, __A __ea, __B __b, __B __eb@P@) {
    while (__b != __eb) {
        if (__a == __ea || @LT(*__b, *__a)@) { return false; }
        if (!(@LT(*__a, *__b)@)) { ++__b; }
        ++__a;
    }
    return true;
}
""",
    "inplace_merge": r"""
template<typename __T@C@>
void inplace_merge(__T *__a, __T *__m, __T *__e@P@) { stable_sort(__a, __e@G@); }
""",
    "nth_element": r"""
template<typename __T@C@>
void nth_element(__T *__a, __T *__n, __T *__e@P@) { if (__n != __e) { sort(__a, __e@G@); } }
""",
    "lexicographical_compare": r"""
template<typename __A, typename __B@C@>
bool lexicographical_compare(__A __a, __A __ea, __B __b, __B __eb@P@) {
    while (__b != __eb) {
        if (__a == __ea || @LT(*__a, *__b)@) { return true; }
        if (@LT(*__b, *__a)@) { return false; }
        ++__a; ++__b;
    }
    return false;
}
""",
    "is_sorted_until": r"""
template<typename __A@C@>
__A is_sorted_until(__A __a, __A __ea@P@) {
    if (__a == __ea) { return __ea; }
    __A __n = __a;
    ++__n;
    while (__n != __ea) { if (@LT(*__n, *__a)@) { return __n; } __a = __n; ++__n; }
    return __ea;
}
""",
    "is_heap": r"""
template<typename __T@C@>
bool is_heap(__T *__a, __T *__e@P@) {
    long __n = (long)(__e - __a);
    long __i = 1;
    while (__i < __n) { if (@LT(__a[(__i - 1) / 2], __a[__i])@) { return false; } __i = __i + 1; }
    return true;
}
""",
    "minmax_element": r"""
template<typename __A@C@>
pair<__A, __A> minmax_element(__A __a, __A __ea@P@) {
    __A __lo = __a;
    __A __hi = __a;
    while (__a != __ea) {
        if (@LT(*__a, *__lo)@) { __lo = __a; }
        if (!(@LT(*__a, *__hi)@)) { __hi = __a; }
        ++__a;
    }
    return pair<__A, __A>(__lo, __hi);
}
""",
    "__span_of": r"""
template<typename __A, typename __T@C@>
pair<__A, __A> __span_of(__A __a, __A __ea, __T __v@P@) {
    while (__a != __ea) { if (!(@LT(*__a, __v)@)) { break; } ++__a; }
    __A __past = __a;
    while (__past != __ea) { if (@LT(__v, *__past)@) { break; } ++__past; }
    return pair<__A, __A>(__a, __past);
}
""",
    "minmax": r"""
template<typename __T@C@>
pair<__T, __T> minmax(__T __a, __T __b@P@) {
    if (@LT(__b, __a)@) { return pair<__T, __T>(__b, __a); }
    return pair<__T, __T>(__a, __b);
}
""",
    "partial_sort_copy": r"""
template<typename __A, typename __T@C@>
__T *partial_sort_copy(__A __a, __A __ea, __T *__b, __T *__eb@P@) {
    __T *__n = __b;
    while (__a != __ea) {
        __T *__i = __n;
        while (__i != __b && @LT(*__a, *(__i - 1))@) { __i = __i - 1; }
        if (__i != __eb) {
            __T *__j = __n == __eb ? __n - 1 : __n;
            while (__j != __i) { *__j = *(__j - 1); __j = __j - 1; }
            *__i = *__a;
            if (__n != __eb) { __n = __n + 1; }
        }
        ++__a;
    }
    return __n;
}
""",
}

_WITHOUT_ORDER = {
    # Into what writes as it is assigned to: said as the call that is, since
    # what is copied may be an object as much as what it is written through.
    "__copy_out": r"""
template<typename __A, typename __O>
__O __copy_out(__A __a, __A __ea, __O __o) {
    while (__a != __ea) { __o.operator=(*__a); ++__a; }
    return __o;
}
""",
    "is_permutation": r"""
template<typename __A, typename __B>
bool __is_permutation(__A __a, __A __ea, __B __b, __B __eb) {
    __A __i = __a;
    __B __j = __b;
    while (__i != __ea && __j != __eb) { ++__i; ++__j; }
    if (__i != __ea || __j != __eb) { return false; }
    __i = __a;
    while (__i != __ea) {
        long __n = 0;
        __A __k = __a;
        while (__k != __ea) { if (*__k == *__i) { __n = __n + 1; } ++__k; }
        __j = __b;
        while (__j != __eb) { if (*__j == *__i) { __n = __n - 1; } ++__j; }
        if (__n != 0) { return false; }
        ++__i;
    }
    return true;
}
template<typename __A, typename __B>
bool is_permutation(__A __a, __A __ea, __B __b) {
    __B __eb = __b;
    __A __i = __a;
    while (__i != __ea) { ++__eb; ++__i; }
    return __is_permutation(__a, __ea, __b, __eb);
}
template<typename __A, typename __B>
bool is_permutation(__A __a, __A __ea, __B __b, __B __eb) { return __is_permutation(__a, __ea, __b, __eb); }
""",
    "partition": r"""
template<typename __A, typename __P>
__A partition(__A __a, __A __ea, __P __wanted) {
    while (true) {
        while (true) {
            if (__a == __ea) { return __a; }
            if (!__wanted(*__a)) { break; }
            ++__a;
        }
        while (true) {
            --__ea;
            if (__a == __ea) { return __a; }
            if (__wanted(*__ea)) { break; }
        }
        auto __held = *__a;
        *__a = *__ea;
        *__ea = __held;
        ++__a;
    }
}
""",
    "stable_partition": r"""
template<typename __T, typename __P>
__T *stable_partition(__T *__a, __T *__e, __P __wanted) {
    if (__a == __e) { return __a; }
    if (__e - __a == 1) { return __wanted(*__a) ? __e : __a; }
    __T *__m = __a + (__e - __a) / 2;
    __T *__l = stable_partition(__a, __m, __wanted);
    __T *__r = stable_partition(__m, __e, __wanted);
    if (__l != __m && __m != __r) { rotate(__l, __m, __r); }
    return __l + (__r - __m);
}
""",
    "is_partitioned": r"""
template<typename __A, typename __P>
bool is_partitioned(__A __a, __A __ea, __P __wanted) {
    while (__a != __ea && __wanted(*__a)) { ++__a; }
    while (__a != __ea) { if (__wanted(*__a)) { return false; } ++__a; }
    return true;
}
""",
    "partition_point": r"""
template<typename __A, typename __P>
__A partition_point(__A __a, __A __ea, __P __wanted) {
    while (__a != __ea && __wanted(*__a)) { ++__a; }
    return __a;
}
""",
    "partition_copy": r"""
template<typename __A, typename __O, typename __Q, typename __P>
pair<__O, __Q> partition_copy(__A __a, __A __ea, __O __yes, __Q __no, __P __wanted) {
    while (__a != __ea) {
        if (__wanted(*__a)) { *__yes = *__a; ++__yes; } else { *__no = *__a; ++__no; }
        ++__a;
    }
    return pair<__O, __Q>(__yes, __no);
}
""",
    "search": r"""
template<typename __A, typename __B>
__A search(__A __a, __A __ea, __B __b, __B __eb) {
    while (true) {
        __A __i = __a;
        __B __j = __b;
        while (true) {
            if (__j == __eb) { return __a; }
            if (__i == __ea) { return __ea; }
            if (!(*__i == *__j)) { break; }
            ++__i; ++__j;
        }
        ++__a;
    }
}
template<typename __A, typename __B, typename __Q>
__A search(__A __a, __A __ea, __B __b, __B __eb, __Q __same) {
    while (true) {
        __A __i = __a;
        __B __j = __b;
        while (true) {
            if (__j == __eb) { return __a; }
            if (__i == __ea) { return __ea; }
            if (!__same(*__i, *__j)) { break; }
            ++__i; ++__j;
        }
        ++__a;
    }
}
""",
    "search_n": r"""
template<typename __A, typename __T>
__A search_n(__A __a, __A __ea, long __n, __T __v) {
    if (__n <= 0) { return __a; }
    while (__a != __ea) {
        __A __i = __a;
        long __k = 0;
        while (__i != __ea && *__i == __v) { __k = __k + 1; if (__k == __n) { return __a; } ++__i; }
        if (__i == __ea) { return __ea; }
        __a = __i;
        ++__a;
    }
    return __ea;
}
""",
    "find_end": r"""
template<typename __A, typename __B>
__A find_end(__A __a, __A __ea, __B __b, __B __eb) {
    __A __last = __ea;
    if (__b == __eb) { return __ea; }
    while (__a != __ea) {
        __A __i = __a;
        __B __j = __b;
        while (__i != __ea && __j != __eb && *__i == *__j) { ++__i; ++__j; }
        if (__j == __eb) { __last = __a; }
        ++__a;
    }
    return __last;
}
""",
    "mismatch": r"""
template<typename __A, typename __B>
pair<__A, __B> mismatch(__A __a, __A __ea, __B __b) {
    while (__a != __ea && *__a == *__b) { ++__a; ++__b; }
    return pair<__A, __B>(__a, __b);
}
template<typename __A, typename __B>
pair<__A, __B> mismatch(__A __a, __A __ea, __B __b, __B __eb) {
    while (__a != __ea && __b != __eb && *__a == *__b) { ++__a; ++__b; }
    return pair<__A, __B>(__a, __b);
}
""",
    "swap_ranges": r"""
template<typename __A, typename __B>
__B swap_ranges(__A __a, __A __ea, __B __b) {
    while (__a != __ea) { auto __held = *__a; *__a = *__b; *__b = __held; ++__a; ++__b; }
    return __b;
}
""",
    "unique_copy": r"""
template<typename __A, typename __O>
__O unique_copy(__A __a, __A __ea, __O __o) {
    if (__a == __ea) { return __o; }
    __A __kept = __a;
    *__o = *__a; ++__o; ++__a;
    while (__a != __ea) {
        if (!(*__kept == *__a)) { *__o = *__a; ++__o; __kept = __a; }
        ++__a;
    }
    return __o;
}
""",
    "remove_copy": r"""
template<typename __A, typename __O, typename __T>
__O remove_copy(__A __a, __A __ea, __O __o, __T __v) {
    while (__a != __ea) { if (!(*__a == __v)) { *__o = *__a; ++__o; } ++__a; }
    return __o;
}
""",
    "remove_copy_if": r"""
template<typename __A, typename __O, typename __P>
__O remove_copy_if(__A __a, __A __ea, __O __o, __P __unwanted) {
    while (__a != __ea) { if (!__unwanted(*__a)) { *__o = *__a; ++__o; } ++__a; }
    return __o;
}
""",
    "replace_copy": r"""
template<typename __A, typename __O, typename __T>
__O replace_copy(__A __a, __A __ea, __O __o, __T __was, __T __now) {
    while (__a != __ea) { if (*__a == __was) { *__o = __now; } else { *__o = *__a; } ++__o; ++__a; }
    return __o;
}
""",
    "replace_copy_if": r"""
template<typename __A, typename __O, typename __P, typename __T>
__O replace_copy_if(__A __a, __A __ea, __O __o, __P __wanted, __T __now) {
    while (__a != __ea) { if (__wanted(*__a)) { *__o = __now; } else { *__o = *__a; } ++__o; ++__a; }
    return __o;
}
""",
    "reverse_copy": r"""
template<typename __A, typename __O>
__O reverse_copy(__A __a, __A __ea, __O __o) {
    while (__a != __ea) { --__ea; *__o = *__ea; ++__o; }
    return __o;
}
""",
    "rotate_copy": r"""
template<typename __A, typename __O>
__O rotate_copy(__A __a, __A __m, __A __ea, __O __o) {
    __A __i = __m;
    while (__i != __ea) { *__o = *__i; ++__o; ++__i; }
    while (__a != __m) { *__o = *__a; ++__o; ++__a; }
    return __o;
}
""",
    "generate_n": r"""
template<typename __O, typename __G>
__O generate_n(__O __o, long __n, __G __made) {
    while (__n > 0) { *__o = __made(); ++__o; __n = __n - 1; }
    return __o;
}
""",
    "transform_reduce": r"""
template<typename __A, typename __B, typename __T>
__T transform_reduce(__A __a, __A __ea, __B __b, __T __v) {
    while (__a != __ea) { __v = __v + *__a * *__b; ++__a; ++__b; }
    return __v;
}
template<typename __A, typename __T, typename __R, typename __U>
__T transform_reduce(__A __a, __A __ea, __T __v, __R __joined, __U __made) {
    while (__a != __ea) { __v = __joined(__v, __made(*__a)); ++__a; }
    return __v;
}
""",
    "inclusive_scan": r"""
template<typename __A, typename __O>
__O inclusive_scan(__A __a, __A __ea, __O __o) { return partial_sum(__a, __ea, __o); }
template<typename __A, typename __O, typename __Q>
__O inclusive_scan(__A __a, __A __ea, __O __o, __Q __op) { return partial_sum(__a, __ea, __o, __op); }
""",
    "exclusive_scan": r"""
template<typename __A, typename __O, typename __T>
__O exclusive_scan(__A __a, __A __ea, __O __o, __T __v) {
    while (__a != __ea) { __T __was = __v; __v = __v + *__a; *__o = __was; ++__o; ++__a; }
    return __o;
}
""",
    "divides": "\ntemplate<typename __T> class divides { public: divides() { } __T operator()(const __T &__a, const __T &__b) const { return __a / __b; } };\n",
    "modulus": "\ntemplate<typename __T> class modulus { public: modulus() { } __T operator()(const __T &__a, const __T &__b) const { return __a % __b; } };\n",
    "bit_and": "\ntemplate<typename __T> class bit_and { public: bit_and() { } __T operator()(const __T &__a, const __T &__b) const { return __a & __b; } };\n",
    "bit_or": "\ntemplate<typename __T> class bit_or { public: bit_or() { } __T operator()(const __T &__a, const __T &__b) const { return __a | __b; } };\n",
    "bit_xor": "\ntemplate<typename __T> class bit_xor { public: bit_xor() { } __T operator()(const __T &__a, const __T &__b) const { return __a ^ __b; } };\n",
    "logical_and": "\ntemplate<typename __T> class logical_and { public: logical_and() { } bool operator()(const __T &__a, const __T &__b) const { return __a && __b; } };\n",
    "logical_or": "\ntemplate<typename __T> class logical_or { public: logical_or() { } bool operator()(const __T &__a, const __T &__b) const { return __a || __b; } };\n",
    "logical_not": "\ntemplate<typename __T> class logical_not { public: logical_not() { } bool operator()(const __T &__a) const { return !__a; } };\n",
    "make_reverse_iterator": _BACK,
    "__sort_back": _SORTED_BACK,
    "__swap_rows": r"""
template<typename __T>
void __swap_rows(__T *__a, __T *__b, long __n) {
    while (__n > 0) { __n = __n - 1; __T __held = __a[__n]; __a[__n] = __b[__n]; __b[__n] = __held; }
}
""",
    "__collected": _COLLECTED,
    "__inserter": _INSERTERS,
    "front_inserter": _FRONT_INSERTER,
    "ostream_iterator": _OSTREAM_ITERATOR,
    "istream_iterator": _ISTREAM_ITERATOR,
}


def _both_ways(text: str) -> str:
    """One that compares, with `<` and with what the program gives."""

    plain = re.sub(r"@LT\((.*?)\)@", _less_by_operator, text)
    for mark in ("@C@", "@P@", "@G@"):
        plain = plain.replace(mark, "")
    given = re.sub(r"@LT\((.*?)\)@", r"__less(\1)", text)
    return plain + (
        given.replace("@C@", ", typename __L").replace("@P@", ", __L __less").replace("@G@", ", __less")
    )


def _less_by_operator(found: "re.Match[str]") -> str:
    inside, depth = found.group(1), 0
    for at, one in enumerate(inside):
        depth += (one in "([") - (one in ")]")
        if one == "," and depth == 0:
            return f"{inside[:at].strip()} < {inside[at + 1:].strip()}"
    return inside


_ATOMIC_NAMES = {
    "schar": "signed char", "uchar": "unsigned char", "ushort": "unsigned short",
    "uint": "unsigned int", "ulong": "unsigned long", "llong": "long long",
    "ullong": "unsigned long long",
    **{
        name: name for name in (
            "bool char short int long size_t ptrdiff_t intptr_t uintptr_t int8_t int16_t int32_t "
            "int64_t uint8_t uint16_t uint32_t uint64_t".split()
        )
    },
}


def supplied(text: str, F) -> str:
    """The text with what it names of the above, ahead of where it is named."""

    if re.search(r"\bclass\s+atomic\s*\{", text):
        text = F._map_code(text, lambda part: re.sub(
            r"(?<![\w.>])atomic_(\w+)\b(?!\s*\()",
            lambda one: f"atomic<{_ATOMIC_NAMES[one.group(1)]}>"
            if one.group(1) in _ATOMIC_NAMES else one.group(), part,
        ))
    text = _called_outright(text, F)
    text = _paths_printed(text, F)
    text = _over_anything(_sums_from_zero(text, F), F)
    text = _walked_back(text, F)
    # The free one; each tree has a member of that name.
    text = _named_apart(text, "equal_range", "__span_of", F)
    text = _put_at_the_end(text, F)
    text = _characters_erased(text, F)
    text = _written_out(text, F)
    text = _read_in(text)
    text = re.sub(r"(?<![\w.>])inserter\s*\(\s*([A-Za-z_][\w.]*)\s*,[^;,()]*\([^;()]*\)\s*\)", r"__inserter(\1)", text)
    for _again in range(3):  # one of them may name another
        bare = F._without_literals(text)
        wanted: "list[tuple[int, str]]" = []
        for name, written in _SUPPLIED.items():
            used = re.search(rf"(?<![\w.>~]){name}\s*(?:<[^;{{}}()]*>\s*[({{\w]|\()", bare)
            if used is None or _defined(name, bare, F):
                continue
            wanted.append((used.start(), written))
        if not wanted:
            return text
        at = _outside_everything(bare, min(where for where, _written in wanted))
        text = f"{text[:at]}{''.join(written for _where, written in wanted)}{text[at:]}"
    return text


def _named_apart(text: str, name: str, now: str, F) -> str:
    """Calls of the library's free function `name`, called `now`."""

    bare = F._without_literals(text)
    calls = []
    for one in re.finditer(rf"(?<![\w.>~]){name}\s*(\()", bare):
        shut = F._closing_paren(bare, one.start(1))
        if shut < 0:
            continue
        if re.match(r"\s*(?:const\s*)?(?:noexcept\s*)?\{", bare[shut + 1: shut + 40]):
            if F._depth_at(bare, one.start()) == 0:
                return text  # the program's own
            continue
        if F._depth_at(bare, one.start()) and len(F._split_arguments(text[one.end(): shut])) in (3, 4):
            calls.append(one)
    for one in reversed(calls):
        text = f"{text[:one.start()]}{now}{text[one.start(1):]}"
    return text


def _put_at_the_end(text: str, F) -> str:
    """`inserter(v, v.end())` of a row of elements is `back_inserter(v)`."""

    bare = F._without_literals(text)
    for one in reversed(list(re.finditer(
        r"(?<![\w.>])inserter\s*\(\s*([A-Za-z_][\w.]*)\s*,\s*([A-Za-z_][\w.]*)\s*\.\s*c?end\s*\(\s*\)\s*\)", bare
    ))):
        held = re.sub(r"\b(?:const|struct|class)\b", " ", F._deduced_type(one.group(1), text, one.start()) or "")
        if one.group(1) == one.group(2) and re.match(r"\s*(?:vector|deque|list|string)\b|\s*(?:vector|deque|list)__", held):
            text = f"{text[:one.start()]}back_inserter({one.group(1)}){text[one.end():]}"
    return text


def _characters_erased(text: str, F) -> str:
    """`s.erase(remove(s.begin(), s.end(), ' '), s.end());` of a string.

    A string's own `erase` counts: what goes to the end is a shorter string,
    and one character is one from where it stands.
    """

    bare = F._without_literals(text)
    for one in reversed(list(re.finditer(
        r"(?<=[;{}])(\s*)([A-Za-z_]\w*(?:(?:\.|->)[A-Za-z_]\w*)*)\s*(\.|->)\s*erase\s*(\()", bare
    ))):
        shut = F._closing_paren(bare, one.start(4))
        if shut < 0 or not re.match(r"\s*;", bare[shut + 1: shut + 40]):
            continue
        given = [part.strip() for part in F._split_arguments(text[one.end(): shut])]
        held, step = one.group(2), one.group(3)
        begins, ends = (
            re.compile(rf"{re.escape(held)}\s*{re.escape(step)}\s*c?{end}\s*\(\s*\)") for end in ("begin", "end")
        )
        if not given or not (
            len(given) == 2 and ends.fullmatch(given[1])
            and re.match(r"(?:remove|remove_if|unique|find|find_if)\s*\(", given[0]) or begins.match(given[0])
        ):
            continue
        kind = F._deduced_type(held, text, one.start(2)) or ""
        if re.sub(r"\b(?:const|struct|class)\b|[&*]", " ", kind).strip() != "string":
            continue
        place = f"(unsigned long)(({given[0]}) - {held}{step}begin())"
        if len(given) == 1:
            made = f"erase({place}, 1)"
        elif len(given) == 2 and ends.fullmatch(given[1]):
            made = f"resize({place})"
        else:
            continue
        text = f"{text[:one.end(3)]}{made}{text[shut + 1:]}"
    return text


def _read_in(text: str) -> str:
    """`vector<int> v{istream_iterator<int>(in), istream_iterator<int>()};`"""

    if "istream_iterator" not in text:
        return text
    begun = r"istream_iterator\s*<[^;{}()]*>\s*[({]\s*[A-Za-z_][\w.]*\s*[)}]"
    ended = r"istream_iterator\s*<[^;{}()]*>\s*(?:\(\s*\)|\{\s*\})"
    kind = r"(?:vector|deque|list)\s*<[^;{}()]*>"
    return re.sub(
        rf"(?<![\w.>])({kind})\s+([A-Za-z_]\w*)\s*[({{]\s*(\(\s*)?({begun})\s*(?(3)\))\s*,\s*({ended})\s*[)}}]\s*;",
        r"\1 \2 = __collected((\1 *)0, \4, \5);", text,
    )


def _written_out(text: str, F) -> str:
    """`copy(s.begin(), s.end(), ostream_iterator<string>(cout, ","))`."""

    bare = F._without_literals(text)
    if re.search(r"\bO copy\(", bare) is None:
        return text
    for one in reversed(list(re.finditer(r"(?<![\w.>~])copy\s*(\()", bare))):
        shut = F._closing_paren(bare, one.start(1))
        given = F._split_arguments(text[one.end(): shut]) if shut > 0 else []
        if len(given) == 3 and re.match(
            r"\s*(?:ostream_iterator\s*<|(?:back_|front_|__)?inserter\s*\()", given[2]
        ):
            text = f"{text[:one.start()]}__copy_out{text[one.start(1):]}"
    return text


def _defined(name: str, bare: str, F) -> bool:
    """Whether the text has a class or a function of that name already."""

    if re.search(rf"\b(?:class|struct)\s+{name}\s*(?::[^;{{]*)?\{{", bare):
        return True
    for found in re.finditer(rf"[\w>&*]\s+[&*]*{name}\s*(\()", bare):
        shut = F._closing_paren(bare, found.start(1))
        if shut > 0 and re.match(r"\s*(?:const\s*)?(?:noexcept\s*)?\{", bare[shut + 1: shut + 40]):
            if re.search(r"\b(?:return|else)\s+$", bare[max(0, found.start() - 8): found.start(1) - len(name)]):
                continue
            return True
    return False


def _outside_everything(bare: str, at: int) -> int:
    """Where the top-level declaration that holds `at` begins."""

    depth, begins = 0, 0
    for index in range(at):
        one = bare[index]
        if one == "{":
            depth += 1
        elif one == "}":
            depth -= 1
            if depth == 0:
                begins = index + 1
                after = re.match(r"\s*;", bare[begins: begins + 40])
                if after is not None:
                    begins += after.end()
        elif one == ";" and depth == 0:
            begins = index + 1
        elif one == "\n" and depth == 0:
            line = bare[bare.rfind("\n", 0, index) + 1: index]
            if line.lstrip().startswith("#") and not line.endswith("\\"):
                begins = index + 1
    return begins


_A_WALK = re.compile(
    r"(?<![\w.>])((?:[A-Za-z_]\w*\s*(?:\[[^\[\]();]*\])?\s*(?:\.|->)\s*)*[A-Za-z_]\w*(?:\s*\[[^\[\]();]*\])?)"
    r"\s*(\.|->)\s*c?(rbegin|rend)\s*\(\s*\)"
)


def _walked_back(text: str, F) -> str:
    """`v.rbegin()` of what keeps its elements in a row."""

    if not re.search(r"\bc?rbegin\s*\(", text):
        return text
    bare = F._without_literals(text)
    changed = False
    for found in reversed(list(_A_WALK.finditer(bare))):
        held = F._deduced_type(found.group(1), text, found.start()) or ""
        owner = re.sub(r"\b(?:const|struct|class)\b|[&*]", " ", held).split()
        if not owner:
            continue
        name = re.match(r"\w+", owner[0]).group().split("__")[0]
        if name not in ("vector", "string", "wstring", "array", "deque"):
            continue
        end = "end" if found.group(3) == "rbegin" else "begin"
        text = (
            f"{text[:found.start()]}make_reverse_iterator("
            f"{found.group(1)}{found.group(2)}{end}()){text[found.end():]}"
        )
        changed = True
    if not changed:
        return text
    return _collected(text, F)


def _collected(text: str, F) -> str:
    """`string r(s.rbegin(), s.rend())`: filled one at a time."""

    walk = r"make_reverse_iterator\([^;()]*\(\)\)"
    kind = r"string|(?:vector|deque|list)\s*<[^;{}()]*>"
    at = r"make_reverse_iterator(\([^;()]*\(\))\)"
    text = re.sub(
        rf"(?<![\w.>])(?:stable_)?sort\s*\(\s*{at}\s*,\s*{at}",
        lambda one: f"__sort_back({one.group(1)[1:]}, {one.group(2)[1:]}", text,
    )
    text = re.sub(
        rf"(?<![\w.>])({kind})\s+([A-Za-z_]\w*)\s*[({{]\s*({walk})\s*,\s*({walk})\s*[)}}]\s*;",
        r"\1 \2 = __collected((\1 *)0, \3, \4);", text,
    )
    return re.sub(
        rf"(?<![\w.>])({kind})\s*[({{]\s*({walk})\s*,\s*({walk})\s*[)}}]",
        r"__collected((\1 *)0, \2, \3)", text,
    )


#: Written here over pointers, each with what does it over anything walked.
_OVER_ANYTHING = {
    "max_element": _both_ways(r"""
template<typename __A@C@>
__A __any_max_element(__A __a, __A __ea@P@) {
    __A __best = __a;
    while (__a != __ea) { if (@LT(*__best, *__a)@) { __best = __a; } ++__a; }
    return __best;
}
"""),
    "min_element": _both_ways(r"""
template<typename __A@C@>
__A __any_min_element(__A __a, __A __ea@P@) {
    __A __best = __a;
    while (__a != __ea) { if (@LT(*__a, *__best)@) { __best = __a; } ++__a; }
    return __best;
}
"""),
    "is_sorted": _both_ways(r"""
template<typename __A@C@>
bool __any_is_sorted(__A __a, __A __ea@P@) {
    if (__a == __ea) { return true; }
    __A __n = __a;
    ++__n;
    while (__n != __ea) { if (@LT(*__n, *__a)@) { return false; } __a = __n; ++__n; }
    return true;
}
"""),
    "equal": r"""
template<typename __A, typename __B>
bool __any_equal(__A __a, __A __ea, __B __b) {
    while (__a != __ea) { if (!(*__a == *__b)) { return false; } ++__a; ++__b; }
    return true;
}
template<typename __A, typename __B>
bool __any_equal(__A __a, __A __ea, __B __b, __B __eb) {
    while (__a != __ea && __b != __eb) { if (!(*__a == *__b)) { return false; } ++__a; ++__b; }
    return __a == __ea && __b == __eb;
}
""",
    "replace": r"""
template<typename __A, typename __T>
void __any_replace(__A __a, __A __ea, __T __was, __T __now) {
    while (__a != __ea) { if (*__a == __was) { *__a = __now; } ++__a; }
}
""",
    "replace_if": r"""
template<typename __A, typename __P, typename __T>
void __any_replace_if(__A __a, __A __ea, __P __wanted, __T __now) {
    while (__a != __ea) { if (__wanted(*__a)) { *__a = __now; } ++__a; }
}
""",
    "reverse": r"""
template<typename __A>
void __any_reverse(__A __a, __A __ea) {
    while (__a != __ea) {
        --__ea;
        if (__a == __ea) { return; }
        auto __held = *__a;
        *__a = *__ea;
        *__ea = __held;
        ++__a;
    }
}
""",
    "unique": r"""
template<typename __A>
__A __any_unique(__A __a, __A __ea) {
    if (__a == __ea) { return __ea; }
    __A __o = __a;
    ++__a;
    while (__a != __ea) { if (!(*__o == *__a)) { ++__o; *__o = *__a; } ++__a; }
    ++__o;
    return __o;
}
""",
    "adjacent_find": r"""
template<typename __A>
__A __any_adjacent_find(__A __a, __A __ea) {
    if (__a == __ea) { return __ea; }
    __A __n = __a;
    ++__n;
    while (__n != __ea) { if (*__a == *__n) { return __a; } __a = __n; ++__n; }
    return __ea;
}
""",
    "remove": r"""
template<typename __A, typename __T>
__A __any_remove(__A __a, __A __ea, __T __v) {
    __A __o = __a;
    while (__a != __ea) { if (!(*__a == __v)) { *__o = *__a; ++__o; } ++__a; }
    return __o;
}
""",
    "remove_if": r"""
template<typename __A, typename __P>
__A __any_remove_if(__A __a, __A __ea, __P __unwanted) {
    __A __o = __a;
    while (__a != __ea) { if (!__unwanted(*__a)) { *__o = *__a; ++__o; } ++__a; }
    return __o;
}
""",
}


_SUPPLIED = {
    **{name: _both_ways(text) for name, text in _ALGORITHMS.items()},
    **_WITHOUT_ORDER,
    **{f"__any_{name}": text for name, text in _OVER_ANYTHING.items()},
}


def _over_anything(text: str, F) -> str:
    """`equal(l.begin(), l.end(), v.begin())` where one end is no pointer."""

    bare = F._without_literals(text)
    named = "|".join(sorted(_OVER_ANYTHING, key=len, reverse=True))
    for found in reversed(list(re.finditer(rf"(?<![\w.>~])({named})\s*(\()", bare))):
        name = found.group(1)
        shut = F._closing_paren(bare, found.start(2))
        if shut < 0 or re.match(r"\s*(?:const\s*)?\{", bare[shut + 1: shut + 40]):
            continue
        given = [one.strip() for one in F._split_arguments(text[found.end(): shut])]
        walks = given[:1] + (given[2:3] if name == "equal" else [])
        heads = re.findall(
            rf"\btemplate\s*<[^;{{}}]*>[^;{{}}()]*[\s*&]{name}\s*\(\s*(\w+\s*\*?\s*\w+)", bare
        )
        if not heads or any(
            re.fullmatch(r"T \*first|__It (?:__)?first", " ".join(one.split())) is None for one in heads
        ):
            continue  # the program has one of its own
        if len(given) == 4 and name == "equal" or any(_no_pointer(one, text, found.start(), F) for one in walks):
            text = f"{text[:found.start()]}__any_{text[found.start():]}"
    return text


def _no_pointer(first: str, text: str, at: int, F) -> bool:
    kind = (F._deduced_type(first, text, at) or "").strip()
    if kind:
        return not kind.endswith("*")
    walked = re.fullmatch(r"([A-Za-z_]\w*)\s*\.\s*begin\s*\(\s*\)", first)
    return walked is not None and re.search(
        rf"\b(?:list|set|multiset|map)\s*<[^;{{}}()]*>\s*&?\s*{walked.group(1)}\b", text[:at]
    ) is not None


def _sums_from_zero(text: str, F) -> str:
    """`reduce(a, b)`: from a zero of what is summed."""

    bare = F._without_literals(text)
    for found in reversed(list(re.finditer(r"(?<![\w.>])reduce\s*(\()", bare))):
        shut = F._closing_paren(bare, found.start(1))
        given = F._split_arguments(text[found.end(): shut]) if shut > 0 else []
        if len(given) != 2:
            continue
        element = _what_is_walked(given[0].strip(), text, found.start(), F)
        if element is None:
            continue
        text = f"{text[:shut]}, ({element})0{text[shut:]}"
    return text


def _what_is_walked(first: str, text: str, at: int, F) -> "str | None":
    """The type of `*first`: of a pointer, or of what a container holds."""

    kind = F._deduced_type(first, text, at) or ""
    if not kind.rstrip().endswith("*"):
        walked = re.fullmatch(r"(.+?)(?:\.|->)\s*c?r?begin\s*\(\s*\)(?:\s*\+\s*\w+)?", first, re.S)
        if walked is None:
            return None
        held = re.sub(r"[&*]\s*$", "", (F._deduced_type(walked.group(1).strip(), text, at) or "").strip())
        if "<" not in held and walked.group(1).strip().isidentifier():
            # Read under its own name by now; its declaration still says.
            for said in re.finditer(
                rf"((?:vector|list|deque|array|set|multiset)\s*<[^;{{}}()]*>)\s*&?\s*{walked.group(1).strip()}\b", text[:at]
            ):
                held = said.group(1)
        parts = re.fullmatch(r"(?:const\s+)?(?:vector|list|deque|array|set|multiset)\s*<(.*)>", held.strip(), re.S)
        if parts is None:
            return None
        return F._split_arguments(parts.group(1))[0].strip()
    return re.sub(r"\bconst\b", "", kind.rstrip()[:-1]).strip()


def _called_outright(text: str, F) -> str:
    """`invoke(f, a, b)` as `f(a, b)`, `not_fn(f)` as the lambda it is, and
    two arrays given to `swap`."""

    at = len(text) + 1
    while True:
        bare = F._without_literals(text)
        found = None
        for one in re.finditer(r"(?<![\w.>])(invoke|not_fn|swap)\s*(\()", bare):
            if one.start() >= at:
                break
            found = one
        if found is None:
            return text
        at = found.start()
        shut = F._closing_paren(bare, found.start(2))
        if shut < 0 or re.match(r"\s*(?:const\s*)?(?:noexcept\s*)?\{", bare[shut + 1: shut + 30]):
            continue
        name = found.group(1)
        given = [one.strip() for one in F._split_arguments(text[found.end(): shut])]
        if name == "swap":
            bounds = [
                F._array_bound(one, text, at) if one.isidentifier() else None for one in given
            ]
            if len(given) != 2 or None in bounds or bounds[0] != bounds[1]:
                continue
            made = f"__swap_rows(&{given[0]}[0], &{given[1]}[0], {bounds[0]})"
        elif re.search(rf"[\w>&*]\s+[&*]*{name}\s*\([^;{{}}]*\)\s*\{{", bare):
            continue  # the program's own
        elif name == "not_fn":
            if len(given) != 1 or not given[0].isidentifier():
                continue
            held = "" if re.search(
                rf"[\w>&*]\s+[&*]*{given[0]}\s*\([^;{{}}]*\)\s*\{{", bare
            ) else given[0]
            made = f"[{held}](const auto &__a) {{ return !{given[0]}(__a); }}"
        else:
            member = re.fullmatch(r"&\s*([A-Za-z_]\w*)\s*::\s*([A-Za-z_]\w*)", given[0])
            if member is not None and len(given) > 1:
                kind = F._deduced_type(given[1], text, at) or ""
                step = "->" if kind.rstrip().endswith("*") else "."
                called = f"({given[1]}){step}{member.group(2)}"
                if given[1].isidentifier():
                    called = f"{given[1]}{step}{member.group(2)}"
                from .cpp_second_reading import _hides

                if _hides(given[1], member.group(1), member.group(2), text, at, F):
                    called = (
                        f"static_cast<{member.group(1)} *>({'' if step == '->' else '&'}{given[1]})"
                        f"->{member.group(2)}"
                    )
                if F._parameter_lists(text, member.group(1), member.group(2)):
                    called += f"({', '.join(given[2:])})"
                made = called
            else:
                called = given[0] if given[0].isidentifier() or given[0].startswith("[") else f"({given[0]})"
                made = f"{called}({', '.join(given[1:])})"
        text = f"{text[:at]}{made}{text[shut + 1:]}"


def _paths_printed(text: str, F) -> str:
    """`cout << p` with a `filesystem::path`: quoted, as `quoted` does it."""

    held = None
    for head in F._CLASS_HEAD.finditer(text):
        if head.group(2) == "path" and "extension" in text[head.end(): head.end() + 9000]:
            held = F._matching(text, head.end() - 1)
    if held is None or not re.search(r"\bclass\s+ostream\b", text):
        return text
    if re.search(r"operator\s*<<\s*\([^()]*,\s*(?:const\s+)?path\b", text):
        return text
    at = max(held, F._matching(text, re.search(r"\bclass\s+ostream\b[^;{]*\{", text).end() - 1))
    at = text.index(";", at) + 1
    return (
        text[:at] + " inline ostream &operator<<(ostream &__out, const path &__p) { "
        "const char *__s = __p.c_str(); __out.put((char)34); "
        "while (*__s) { if (*__s == 34 || *__s == 92) { __out.put((char)92); } __out.put(*__s); ++__s; } "
        "__out.put((char)34); return __out; } " + text[at:]
    )
