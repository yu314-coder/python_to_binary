"""<stdio.h> for a program that opens files, and <errno.h>.

The <stdio.h> every program gets knows the three streams it starts with and
nothing else. One that names `fopen` or anything that goes with it is given
this form instead, in which a FILE is a file with room for a block of what is
read ahead or waiting to be written.
"""

from __future__ import annotations

#: What asks for this form: the names only it has.
FILE_NAMES = frozenset(
    "fopen fclose fread fwrite feof ferror clearerr fseek ftell rewind fgetpos fsetpos "
    "setvbuf setbuf perror remove rename".split()
)

#: What a program may well have a function of its own called.
_OFTEN_ITS_OWN = ("remove", "rename")

ERRNO_H = """
int errno;
#define EPERM 1
#define ENOENT 2
#define EINTR 4
#define EIO 5
#define EBADF 9
#define ECHILD 10
#define ENOMEM 12
#define EACCES 13
#define EFAULT 14
#define EBUSY 16
#define EEXIST 17
#define ENODEV 19
#define ENOTDIR 20
#define EISDIR 21
#define EINVAL 22
#define ENFILE 23
#define EMFILE 24
#define EFBIG 27
#define ENOSPC 28
#define ESPIPE 29
#define EROFS 30
#define EPIPE 32
#define EDOM 33
#define ERANGE 34
#ifdef __py2bin_darwin__
#define EAGAIN 35
#define EWOULDBLOCK 35
#define ENAMETOOLONG 63
#define ENOTEMPTY 66
#define ENOSYS 78
#define EOVERFLOW 84
#define EILSEQ 92
#else
#ifdef _WIN32
#define EAGAIN 11
#define EWOULDBLOCK 140
#define ENAMETOOLONG 38
#define ENOSYS 40
#define ENOTEMPTY 41
#define EILSEQ 42
#define EOVERFLOW 132
#else
#define EAGAIN 11
#define EWOULDBLOCK 11
#define ENAMETOOLONG 36
#define ENOSYS 38
#define ENOTEMPTY 39
#define EOVERFLOW 75
#define EILSEQ 84
#endif
#endif
"""

#: What each number is called, as the platform's own C library says it.
STRERROR = """
#include <errno.h>
static char __py2bin_error_text[40];
char *strerror(int __n) {
    int __k = 0; int __i = 0; unsigned int __v; char __rev[12];
    const char *__lead;
    if (__n == EPERM) { return "Operation not permitted"; }
    if (__n == ENOENT) { return "No such file or directory"; }
    if (__n == EINTR) { return "Interrupted system call"; }
    if (__n == EIO) { return "Input/output error"; }
    if (__n == EBADF) { return "Bad file descriptor"; }
    if (__n == EACCES) { return "Permission denied"; }
    if (__n == EFAULT) { return "Bad address"; }
    if (__n == EEXIST) { return "File exists"; }
    if (__n == ENOTDIR) { return "Not a directory"; }
    if (__n == EISDIR) { return "Is a directory"; }
    if (__n == EINVAL) { return "Invalid argument"; }
    if (__n == ENOSPC) { return "No space left on device"; }
    if (__n == EPIPE) { return "Broken pipe"; }
#ifdef __py2bin_darwin__
    if (__n == 0) { return "Undefined error: 0"; }
    if (__n == ENOMEM) { return "Cannot allocate memory"; }
    if (__n == EBUSY) { return "Resource busy"; }
    if (__n == EDOM) { return "Numerical argument out of domain"; }
    if (__n == ERANGE) { return "Result too large"; }
    if (__n == EMFILE) { return "Too many open files"; }
    if (__n == EAGAIN) { return "Resource temporarily unavailable"; }
    if (__n == ENOTEMPTY) { return "Directory not empty"; }
    __lead = "Unknown error: ";
#else
#ifdef _WIN32
    if (__n == 0) { return "No error"; }
    if (__n == ENOMEM) { return "Not enough space"; }
    if (__n == EBUSY) { return "Resource device"; }
    if (__n == EDOM) { return "Domain error"; }
    if (__n == ERANGE) { return "Result too large"; }
    if (__n == EMFILE) { return "Too many open files"; }
    if (__n == EAGAIN) { return "Resource temporarily unavailable"; }
    if (__n == ENOTEMPTY) { return "Directory not empty"; }
    return "Unknown error";
#else
    if (__n == 0) { return "Success"; }
    if (__n == ENOMEM) { return "Cannot allocate memory"; }
    if (__n == EBUSY) { return "Device or resource busy"; }
    if (__n == EDOM) { return "Numerical argument out of domain"; }
    if (__n == ERANGE) { return "Numerical result out of range"; }
    if (__n == EMFILE) { return "Too many open files"; }
    if (__n == EAGAIN) { return "Resource temporarily unavailable"; }
    if (__n == ENOTEMPTY) { return "Directory not empty"; }
    __lead = "Unknown error ";
#endif
#endif
    while (__lead[__k]) { __py2bin_error_text[__k] = __lead[__k]; __k = __k + 1; }
    __v = __n < 0 ? 0u - (unsigned int)__n : (unsigned int)__n;
    if (__n < 0) { __py2bin_error_text[__k] = 45; __k = __k + 1; }
    do { __rev[__i] = (char)(48 + __v % 10); __i = __i + 1; __v = __v / 10; } while (__v);
    while (__i > 0) { __i = __i - 1; __py2bin_error_text[__k] = __rev[__i]; __k = __k + 1; }
    __py2bin_error_text[__k] = 0;
    return __py2bin_error_text;
}
"""

_STREAMS = """
#include <stdlib.h>
#include <errno.h>
#include <py2bin_fs.h>
/* 0, 1 and 2 are the streams a program starts with, and 3 is any file it
   opened: what may be done with it (1 read, 2 write, 4 always at the end),
   its handle, and one block that holds either what was read ahead or - with
   `__writes` set - what has not been written yet. */
typedef struct __py2bin_file {
    int __py2bin_fd; int __may; int __text; int __end; int __bad;
    int __back; int __writes; int __n; int __at;
    int __how; long long __h; char *__room; struct __py2bin_file *__next;
} FILE;
static FILE __py2bin_stdin_file = { 0 };
static FILE __py2bin_stdout_file = { 1 };
static FILE __py2bin_stderr_file = { 2 };
static FILE *__py2bin_files;
static int __py2bin_files_noted;
static int __py2bin_files_over;
#define stdin (&__py2bin_stdin_file)
#define stdout (&__py2bin_stdout_file)
#define stderr (&__py2bin_stderr_file)
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#define BUFSIZ 1024
#define FOPEN_MAX 20
#define FILENAME_MAX 1024
#define _IOFBF 0
#define _IOLBF 1
#define _IONBF 2
typedef long long fpos_t;
static int __py2bin_file_flush(FILE *__s) {
    int __n = __s->__n;
    long long __put;
    if (!__s->__writes || __n == 0) { return 0; }
    __s->__n = 0;
    if (__s->__may & 4) { __py2bin_file_seek(__s->__h, 0, 2); }
#ifdef _WIN32
    __put = __py2bin_file_write_lines(__s->__h, __s->__room, __n, __s->__text);
#else
    __put = __py2bin_file_write(__s->__h, __s->__room, __n);
#endif
    if (__put != __n) { __s->__bad = 1; errno = EIO; return -1; }
    return 0;
}
/* Where the file is becomes where the program is in it. */
static int __py2bin_file_settle(FILE *__s) {
    int __answer = __py2bin_file_flush(__s);
    if (!__s->__writes && (__s->__at < __s->__n || __s->__back)) {
        __py2bin_file_seek(__s->__h, (long long)(__s->__at - __s->__n - (__s->__back ? 1 : 0)), 1);
    }
    __s->__writes = 0; __s->__n = 0; __s->__at = 0; __s->__back = 0;
    return __answer;
}
static int __py2bin_file_fill(FILE *__s) {
    long long __got;
    if (!(__s->__may & 1)) { __s->__bad = 1; errno = EBADF; return 0; }
    if (__s->__writes) { __py2bin_file_settle(__s); }
    __s->__at = 0;
    __s->__n = 0;
    __got = __py2bin_file_read(__s->__h, __s->__room, 4096);
    if (__got < 0) { __s->__bad = 1; errno = EIO; return 0; }
    if (__got == 0) { __s->__end = 1; return 0; }
    __s->__n = (int)__got;
    return 1;
}
static int __py2bin_file_take(FILE *__s) {
    int __c;
    if (__s->__py2bin_fd == 0) {
        __c = __py2bin_in_take();
        if (__c < 0) { __s->__end = 1; }
        return __c;
    }
    if (__s->__py2bin_fd < 3) { __s->__bad = 1; errno = EBADF; return -1; }
    if (__s->__back) { __c = __s->__back - 1; __s->__back = 0; return __c; }
    /* Once the end was met it is the end, until the program says otherwise. */
    if (__s->__end) { return -1; }
    for (;;) {
        if (__s->__writes || __s->__at >= __s->__n) {
            if (!__py2bin_file_fill(__s)) { return -1; }
        }
        __c = (int)(unsigned char)__s->__room[__s->__at];
        __s->__at = __s->__at + 1;
        if (__c != 13 || !__s->__text) { return __c; }
        if (__s->__at >= __s->__n && !__py2bin_file_fill(__s)) { __s->__end = 0; return __c; }
        if (__s->__room[__s->__at] != 10) { return __c; }
    }
}
static int __py2bin_file_peek(FILE *__s) {
    int __c;
    if (__s->__py2bin_fd == 0) {
        __c = __py2bin_in_peek();
        if (__c < 0) { __s->__end = 1; }
        return __c;
    }
    {
        /* Put back where it was, so there is still room for the one the
           program may put back itself. */
        int __had = __s->__back;
        __c = __py2bin_file_take(__s);
        if (__c < 0) { return __c; }
        if (__had || __s->__at == 0) { __s->__back = __c + 1; }
        else { __s->__at = __s->__at - 1; }
    }
    return __c;
}
static size_t __py2bin_file_put(FILE *__s, const char *__from, size_t __n) {
    size_t __i = 0;
    if (__s->__py2bin_fd == 1 || __s->__py2bin_fd == 2) {
        char __piece[512];
        int __k = 0;
        for (__i = 0; __i <= __n; __i = __i + 1) {
            if (__k > 0 && (__i == __n || __from[__i] == 0 || __k == 511)) {
                __piece[__k] = 0;
                if (__s->__py2bin_fd == 1) { printf("%s", __piece); } else { fprintf(stderr, "%s", __piece); }
                __k = 0;
            }
            if (__i == __n) { break; }
            if (__from[__i] == 0) {
                if (__s->__py2bin_fd == 1) { printf("%c", 0); } else { fprintf(stderr, "%c", 0); }
            } else { __piece[__k] = __from[__i]; __k = __k + 1; }
        }
        return __n;
    }
    if (!(__s->__may & 2)) { __s->__bad = 1; errno = EBADF; return 0; }
    if (!__s->__writes) { __py2bin_file_settle(__s); __s->__writes = 1; }
    while (__i < __n) {
        if (__s->__n == 4096 && __py2bin_file_flush(__s) != 0) { return __i; }
        __s->__room[__s->__n] = __from[__i];
        __s->__n = __s->__n + 1;
        __i = __i + 1;
    }
    if ((__py2bin_files_over || __s->__how == 2) && __py2bin_file_flush(__s) != 0) { return 0; }
    if (__s->__how == 1) {
        for (__i = 0; __i < __n; __i = __i + 1) { if (__from[__i] == 10) { __i = __n; if (__py2bin_file_flush(__s) != 0) { return 0; } } }
    }
    return __n;
}
static int __py2bin_file_put_text(FILE *__s, const char *__text) {
    size_t __n = 0;
    while (__text[__n]) { __n = __n + 1; }
    return __py2bin_file_put(__s, __text, __n) == __n ? (int)__n : -1;
}
/* What was never closed is written when the program ends. */
static void __py2bin_files_ended(void) {
    FILE *__s = __py2bin_files;
    __py2bin_files_over = 1;
    while (__s) { __py2bin_file_flush(__s); __s = __s->__next; }
}
FILE *fopen(const char *__path, const char *__mode) {
    FILE *__s;
    long long __h;
    int __first = __mode[0];
    int __both = 0; int __binary = 0; int __fresh = 0; int __i;
    for (__i = 1; __first && __mode[__i]; __i = __i + 1) {
        if (__mode[__i] == 43) { __both = 1; }
        if (__mode[__i] == 98) { __binary = 1; }
        if (__mode[__i] == 120) { __fresh = 1; }
    }
    if (__first != 114 && __first != 119 && __first != 97) { errno = EINVAL; return (FILE *)0; }
    if (__fresh && __py2bin_fs_exists(__path)) { errno = EEXIST; return (FILE *)0; }
    if (__first == 114) { __h = __py2bin_file_open(__path, __both ? 2 : 0, 0); }
    else if (__first == 119) { __h = __py2bin_file_open(__path, __both ? 3 : 1, 0); }
    else { __h = __py2bin_file_open(__path, __both ? 4 : 1, 1); }
    if (__h == -1) {
#ifdef _WIN32
        errno = __py2bin_fs_exists(__path) ? EACCES : ENOENT;
#else
        errno = !__py2bin_fs_exists(__path) ? ENOENT : (__py2bin_fs_is_directory(__path) ? EISDIR : EACCES);
#endif
        return (FILE *)0;
    }
    __s = (FILE *)malloc(sizeof(FILE));
    if (__s) { __s->__room = (char *)malloc((size_t)4096); }
    if (!__s || !__s->__room) { __py2bin_file_close(__h); errno = ENOMEM; return (FILE *)0; }
    __s->__py2bin_fd = 3;
    __s->__may = (__both ? 3 : (__first == 114 ? 1 : 2)) | (__first == 97 ? 4 : 0);
    __s->__text = __py2bin_file_is_text(__binary);
    __s->__how = 0; __s->__end = 0; __s->__bad = 0; __s->__back = 0; __s->__writes = 0; __s->__n = 0; __s->__at = 0;
    __s->__h = __h;
    __s->__next = __py2bin_files;
    __py2bin_files = __s;
    if (!__py2bin_files_noted) { __py2bin_files_noted = 1; atexit(__py2bin_files_ended); }
    return __s;
}
int fflush(FILE *__s) {
    int __answer = 0;
    if (__s) { return __s->__py2bin_fd == 3 ? __py2bin_file_flush(__s) : 0; }
    __s = __py2bin_files;
    while (__s) { if (__py2bin_file_flush(__s) != 0) { __answer = -1; } __s = __s->__next; }
    return __answer;
}
int fclose(FILE *__s) {
    FILE **__link = &__py2bin_files;
    int __answer;
    if (__s->__py2bin_fd != 3) { return 0; }
    __answer = __py2bin_file_settle(__s);
    while (*__link && *__link != __s) { __link = &(*__link)->__next; }
    if (*__link) { *__link = __s->__next; }
    __py2bin_file_close(__s->__h);
    __s->__py2bin_fd = -1;
    free(__s->__room);
    free(__s);
    return __answer;
}
size_t fread(void *__into, size_t __each, size_t __many, FILE *__s) {
    char *__to = (char *)__into;
    size_t __want = __each * __many;
    size_t __i = 0;
    int __c;
    if (__want == 0) { return 0; }
    while (__i < __want) {
        __c = __py2bin_file_take(__s);
        if (__c < 0) { break; }
        __to[__i] = (char)__c;
        __i = __i + 1;
    }
    return __i / __each;
}
size_t fwrite(const void *__from, size_t __each, size_t __many, FILE *__s) {
    if (__each * __many == 0) { return 0; }
    return __py2bin_file_put(__s, (const char *)__from, __each * __many) / __each;
}
int feof(FILE *__s) { return __s->__end; }
int ferror(FILE *__s) { return __s->__bad; }
void clearerr(FILE *__s) { __s->__end = 0; __s->__bad = 0; }
int fseek(FILE *__s, long __by, int __from) {
    long long __now;
    if (__s->__py2bin_fd != 3) { errno = ESPIPE; return -1; }
    if (__from < 0 || __from > 2) { errno = EINVAL; return -1; }
    if (__py2bin_file_settle(__s) != 0) { return -1; }
    __now = __py2bin_file_seek(__s->__h, (long long)__by, __from);
    if (__now < 0) { errno = EINVAL; return -1; }
    __s->__end = 0;
    return 0;
}
static long long __py2bin_file_tell(FILE *__s) {
    long long __now;
    int __i;
    if (__s->__py2bin_fd != 3) { errno = ESPIPE; return -1; }
    if (__s->__writes && (__s->__may & 4)) { __py2bin_file_flush(__s); }
    __now = __py2bin_file_seek(__s->__h, 0, 1);
    if (__now < 0) { errno = ESPIPE; return -1; }
    if (__s->__writes) {
        __now = __now + __s->__n;
        if (__s->__text) { for (__i = 0; __i < __s->__n; __i = __i + 1) { if (__s->__room[__i] == 10) { __now = __now + 1; } } }
        return __now;
    }
    return __now - (__s->__n - __s->__at) - (__s->__back ? 1 : 0);
}
long ftell(FILE *__s) { return (long)__py2bin_file_tell(__s); }
void rewind(FILE *__s) { fseek(__s, 0L, 0); __s->__end = 0; __s->__bad = 0; }
int fgetpos(FILE *__s, fpos_t *__at) { *__at = __py2bin_file_tell(__s); return *__at < 0 ? -1 : 0; }
int fsetpos(FILE *__s, const fpos_t *__at) {
    if (__s->__py2bin_fd != 3 || __py2bin_file_settle(__s) != 0) { return -1; }
    if (__py2bin_file_seek(__s->__h, *__at, 0) < 0) { return -1; }
    __s->__end = 0;
    return 0;
}
int setvbuf(FILE *__s, char *__room, int __how, size_t __n) {
    if (__how < 0 || __how > 2) { return -1; }
    __s->__how = __how;
    return 0;
}
void setbuf(FILE *__s, char *__room) { __s->__how = __room ? 0 : 2; }
int fputs(const char *__text, FILE *__s) { return __py2bin_file_put_text(__s, __text) < 0 ? -1 : 1; }
int puts(const char *__text) { printf("%s\\n", __text); return 1; }
int fputc(int __c, FILE *__s) { char __one[1]; __one[0] = (char)__c; return __py2bin_file_put(__s, __one, 1) == 1 ? (int)(unsigned char)__c : -1; }
int putc(int __c, FILE *__s) { return fputc(__c, __s); }
int putchar(int __c) { printf("%c", __c); return (unsigned char)__c; }
"""

_READING = """
int getchar(void) { return __py2bin_file_take(stdin); }
int fgetc(FILE *__stream) { return __py2bin_file_take(__stream); }
int getc(FILE *__stream) { return __py2bin_file_take(__stream); }
int ungetc(int __c, FILE *__stream) {
    if (__c < 0) { return -1; }
    if (__stream->__py2bin_fd == 3) {
        if (!(__stream->__may & 1) || __stream->__back) { return -1; }
        if (__stream->__writes) { __py2bin_file_settle(__stream); }
        __stream->__back = (int)(unsigned char)__c + 1;
        __stream->__end = 0;
        return (int)(unsigned char)__c;
    }
    if (__stream->__py2bin_fd != 0) { return -1; }
    if (!__py2bin_in_back()) {
        if (__py2bin_in_at < 1) { return -1; }
        __py2bin_in_at = __py2bin_in_at - 1;
    }
    __py2bin_in_buf[__py2bin_in_at] = (char)__c;
    __stream->__end = 0;
    return (unsigned char)__c;
}
char *fgets(char *__into, int __n, FILE *__stream) {
    int __i = 0;
    int __c;
    int __was = __stream->__bad;
    if (__n <= 0) { return (char *)0; }
    if (__n == 1) { __into[0] = 0; return __into; }
    __stream->__bad = 0;
    while (__i + 1 < __n) {
        __c = __py2bin_file_take(__stream);
        if (__c < 0) { break; }
        __into[__i] = (char)__c;
        __i = __i + 1;
        if (__c == 10) { break; }
    }
    if (__stream->__bad) { return (char *)0; }
    __stream->__bad = __was;
    if (__i == 0) { return (char *)0; }
    __into[__i] = 0;
    return __into;
}
#include <string.h>
void perror(const char *__text) {
    if (__text && *__text) { fprintf(stderr, "%s: ", __text); }
    fprintf(stderr, "%s\\n", strerror(errno));
}
"""

_BY_NAME = {
    "remove": """
int remove(const char *__p) {
    int __done;
    if (!__py2bin_fs_exists(__p)) { errno = ENOENT; return -1; }
    __done = __py2bin_fs_is_directory(__p) ? __py2bin_fs_rmdir(__p) : __py2bin_fs_unlink(__p);
    if (!__done) { errno = __py2bin_fs_is_directory(__p) ? ENOTEMPTY : EACCES; return -1; }
    return 0;
}
""",
    "rename": """
int rename(const char *__a, const char *__b) {
    if (!__py2bin_fs_exists(__a)) { errno = ENOENT; return -1; }
    if (!__py2bin_fs_rename(__a, __b)) { errno = EACCES; return -1; }
    return 0;
}
""",
}


def _between(text: str, begins: str, ends: str) -> "tuple[int, int]":
    first = text.index(begins)
    return first, text.index(ends, first)


def _put(text: str, before: str, after: str) -> str:
    """The one place a text has something, put in other terms."""

    if text.count(before) != 1:
        raise AssertionError(f"{before!r} is in this header {text.count(before)} times")
    return text.replace(before, after)


def stdio_with_files(plain: str, wanted: "frozenset[str]") -> str:
    """The plain <stdio.h> with its streams, and what reads them, put in terms of files."""

    first, last = _between(plain, "\ntypedef struct __py2bin_file", "#include <stdarg.h>")
    text = plain[:first] + "#include <py2bin_stdin.h>\n" + _STREAMS + plain[last:]
    # What `vfprintf` writes a piece at a time.
    first, last = _between(text, "\nint vfprintf(", "\nint vprintf(")
    writes = text[first:last].replace(
        'fprintf(__stream, "%s", __piece)', "__py2bin_file_put_text(__stream, __piece)"
    ).replace('fprintf(__stream, " ")', '__py2bin_file_put_text(__stream, " ")').replace(
        'fprintf(__stream, "%c", __piece[__j])', "__py2bin_file_put(__stream, __piece + __j, 1)"
    )
    text = text[:first] + writes + text[last:]
    # `fscanf` reads through whichever file it was handed.
    first, last = _between(text, "static int __py2bin_scan_peek(", "static int __py2bin_scan_space(")
    text = (
        text[:first]
        + "static FILE *__py2bin_scanned = &__py2bin_stdin_file;\n"
        + _put(_put(
            text[first:last],
            "return __py2bin_in_peek();", "return __py2bin_file_peek(__py2bin_scanned);",
        ), "return __py2bin_in_take();", "return __py2bin_file_take(__py2bin_scanned);")
        + text[last:]
    )
    first, last = _between(text, "int fscanf(FILE *__stream", "int getchar(void)")
    text = text[:first] + """int fscanf(FILE *__stream, const char *__format, ...) {
    va_list __ap;
    int __got;
    va_start(__ap, __format);
    __py2bin_scanned = __stream;
    __got = __py2bin_vscan((const char **)0, __format, __ap);
    __py2bin_scanned = &__py2bin_stdin_file;
    va_end(__ap);
    return __got;
}
""" + _READING
    return text + "".join(_BY_NAME[one] for one in _OFTEN_ITS_OWN if one in wanted)


def stdlib_with_errno(plain: str) -> str:
    """<stdlib.h> for a program that reads `errno`: a number too large says so."""

    text = plain.replace("    if (__over) { return", "    if (__over) { errno = ERANGE; return", 1)
    text = text.replace(
        "double strtod(const char *__text, char **__end) { return __py2bin_strtod(__text, __end); }",
        """static double __py2bin_strtod_noted(const char *__text, char **__end) {
    double __v = __py2bin_strtod(__text, __end);
    const char *__at = __text;
    while (*__at == 32 || (*__at >= 9 && *__at <= 13)) { __at++; }
    if (*__at == 43 || *__at == 45) { __at++; }
    if (*__at == 46 || (*__at >= 48 && *__at <= 57)) {
        if (__v - __v != 0.0 || (__v != 0.0 && __v < 2.2250738585072014e-308 && __v > -2.2250738585072014e-308)) { errno = ERANGE; }
        else if (__v == 0.0 && !(__at[0] == 48 && (__at[1] == 120 || __at[1] == 88))) {
            while (*__at == 46 || *__at == 48) { __at++; }
            if (*__at >= 49 && *__at <= 57) { errno = ERANGE; }
        }
    }
    return __v;
}
double strtod(const char *__text, char **__end) { return __py2bin_strtod_noted(__text, __end); }""", 1,
    )
    text = text.replace(
        "float strtof(const char *__text, char **__end) { return (float)__py2bin_strtod(__text, __end); }",
        """float strtof(const char *__text, char **__end) {
    double __v = __py2bin_strtod_noted(__text, __end);
    float __f = (float)__v;
    if (__v - __v == 0.0 && (__f - __f != 0.0f || (__f == 0.0f && __v != 0.0))) { errno = ERANGE; }
    return __f;
}""", 1,
    )
    assert "float __f = (float)__v;" in text
    assert "errno = ERANGE; return" in text and "strtod_noted" in text
    return "#include <errno.h>\n" + text
