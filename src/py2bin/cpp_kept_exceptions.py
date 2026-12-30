"""`std::exception_ptr`: an exception kept after its handler has ended.

What is thrown is an object of its own already, and its address and the number
of its type are what a handler is entered with. A pointer to one holds those,
in a record that counts who still wants the object:

    current_exception()     the record of what the innermost handler was
                            entered with, made where it has none
    rethrow_exception(p)    what the record holds, in flight again
    make_exception_ptr(e)   `e` thrown, caught, and asked for

The handler is one of those who want it. Where a handler ends an exception
that has a record, it gives up its share, and whoever gives up the last one
ends the object. A number has no life to end, and its record is only copied.

Written into <exception> for a program that names one of these, and nothing
is different for one that does not.
"""

from __future__ import annotations

import re

PLACE = "/*KEPT EXCEPTIONS*/"
_ASKED = re.compile(
    r"\b(?:exception_ptr|current_exception|rethrow_exception|make_exception_ptr)\b"
)
#: What the C stage is told of the type numbers: whether one is an object.
IS_AN_OBJECT = "__py2bin_thrown_is_an_object"
RELEASE_KEPT = "__py2bin_release_kept"

_WRITTEN = r"""
struct __py2bin_kept { int __wanted; int __kind; long long __at; double __real; int __object; __py2bin_kept *__next; };
static __py2bin_kept *__py2bin_all_kept = 0;
static int __py2bin_kept_busy = 0;
void __py2bin_kept_locked() { while (__py2bin_atomic_swap(&__py2bin_kept_busy, 1) != 0) { } }
void __py2bin_kept_open() { __py2bin_atomic_swap(&__py2bin_kept_busy, 0); }
int __py2bin_give_up_kept(int __kind, long long __at) {
    __py2bin_kept_locked();
    __py2bin_kept *__k = __py2bin_all_kept;
    __py2bin_kept *__before = 0;
    while (__k != 0) {
        if (__k->__at == __at && __k->__kind == __kind) {
            __k->__wanted = __k->__wanted - 1;
            if (__k->__wanted > 0) { __py2bin_kept_open(); return 1; }
            if (__before != 0) { __before->__next = __k->__next; } else { __py2bin_all_kept = __k->__next; }
            __py2bin_kept_open();
            free((void *)__k);
            return 0;
        }
        __before = __k;
        __k = __k->__next;
    }
    __py2bin_kept_open();
    return 0;
}
/* One more who wants it, or - for a number, whose record is all there is of
   it - one fewer: how many that leaves. */
int __py2bin_kept_by(__py2bin_kept *__k, int __more) {
    __py2bin_kept_locked();
    __k->__wanted = __k->__wanted + __more;
    int __left = __k->__wanted;
    __py2bin_kept_open();
    return __left;
}
namespace std {
class exception_ptr {
public:
    __py2bin_kept *__p;
    exception_ptr() { __p = 0; }
    exception_ptr(nullptr_t __o_none) { __p = 0; }
    exception_ptr(const exception_ptr &__o) { __p = __o.__p; if (__p != 0) { __py2bin_kept_by(__p, 1); } }
    void __py2bin_move_from(exception_ptr &__o) { __p = __o.__p; __o.__p = 0; }
    exception_ptr &__py2bin_move_over(exception_ptr &__o) {
        __py2bin_kept *__q = __o.__p; __o.__p = 0; __drop(); __p = __q;
        return *this;
    }
    ~exception_ptr() { __drop(); }
    exception_ptr &operator=(nullptr_t __o_none) { __drop(); return *this; }
    exception_ptr &operator=(const exception_ptr &__o) {
        __py2bin_kept *__q = __o.__p;
        if (__q != 0) { __py2bin_kept_by(__q, 1); }
        __drop();
        __p = __q;
        return *this;
    }
    void __drop() {
        __py2bin_kept *__q = __p;
        __p = 0;
        if (__q == 0) { return; }
        if (__q->__object) { __py2bin_release(__q->__kind, __q->__at); return; }
        if (__py2bin_kept_by(__q, -1) == 0) { free((void *)__q); }
    }
    explicit operator bool() const { return __p != 0; }
    bool operator!() const { return __p == 0; }
    bool operator==(const exception_ptr &__o) const { return __p == __o.__p; }
    bool operator!=(const exception_ptr &__o) const { return __p != __o.__p; }
    bool operator==(nullptr_t __o_none) const { return __p == 0; }
    bool operator!=(nullptr_t __o_none) const { return __p != 0; }
};
exception_ptr current_exception() {
    exception_ptr __o_made;
    __py2bin_caught *__h = __py2bin_handling;
    if (__h == 0) { return __o_made; }
    int __object = __py2bin_thrown_is_an_object(__h->__kind);
    __py2bin_kept_locked();
    __py2bin_kept *__k = __object ? __py2bin_all_kept : 0;
    while (__k != 0) {
        if (__k->__at == __h->__at && __k->__kind == __h->__kind) { break; }
        __k = __k->__next;
    }
    if (__k == 0) {
        __k = (__py2bin_kept *)malloc(sizeof(__py2bin_kept));
        __k->__kind = __h->__kind; __k->__at = __h->__at; __k->__real = __h->__real;
        __k->__object = __object; __k->__wanted = __object; __k->__next = 0;
        if (__object) { __k->__next = __py2bin_all_kept; __py2bin_all_kept = __k; }
    }
    __k->__wanted = __k->__wanted + 1;
    __py2bin_kept_open();
    __o_made.__p = __k;
    return __o_made;
}
void rethrow_exception(const exception_ptr &__o) {
    __py2bin_kept *__k = __o.__p;
    __py2bin_caught *__h = __py2bin_handling;
    int __handled = 0;
    if (__k == 0) { __py2bin_uncaught("std::exception_ptr", "a null exception_ptr rethrown"); }
    /* Thrown again out of its own handler, it goes on with that one's share. */
    while (__h != 0) {
        if (__h->__at == __k->__at && __h->__kind == __k->__kind) { __handled = 1; }
        __h = __h->__above;
    }
    if (__k->__object && !__handled) { __py2bin_kept_by(__k, 1); }
    __py2bin_in_flight = __k->__at; __py2bin_in_flight_real = __k->__real; __py2bin_kind = __k->__kind;
    throw __py2bin_what_is_in_flight;
}
template<typename E> exception_ptr make_exception_ptr(E __args_e) {
    exception_ptr __o_made;
    try { throw __args_e; } catch (...) { __o_made = current_exception(); }
    return __o_made;
}
}
"""


def written(pasted: str, F) -> str:
    """The unit with them, where the program names one."""

    if PLACE not in pasted:
        return pasted
    asked = _ASKED.search(F._without_literals(pasted)) is not None
    said = " ".join(
        re.sub(r"/\*.*?\*/", " ", _WRITTEN, flags=re.S).split("\n")
    )
    return pasted.replace(PLACE, said if asked else "", 1)


def state(text: str) -> str:
    """What the C has to have declared before any of it."""

    return f"static int {IS_AN_OBJECT}(int __kind);\n" if IS_AN_OBJECT in text else ""


def released(emitted: str, whole: str, kinds: "list[int]", release: str) -> str:
    """The function ending an exception, asking first who else wants it."""

    if IS_AN_OBJECT not in whole:
        return emitted
    objects = " || ".join(f"__kind == {one}" for one in kinds) or "0"
    now = emitted.replace(f"static void {release}(", f"static void {release}_now(", 1)
    return (
        f"{now}"
        f"static int {IS_AN_OBJECT}(int __kind) {{ return {objects}; }}\n"
        f"static void {release}(int __kind, long long __at) {{\n"
        f"    if ({IS_AN_OBJECT}(__kind) && __py2bin_give_up_kept(__kind, __at)) {{ return; }}\n"
        f"    {release}_now(__kind, __at);\n}}\n"
    )
