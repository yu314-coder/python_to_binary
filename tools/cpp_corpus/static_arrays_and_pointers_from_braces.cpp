// Static arrays from braces keep their storage: a table of names and a running sum
#include <cstdio>
const char *at(int i) { static const char *names[2]{"zero", "one"}; return names[i]; }
int sum() { static int xs[3]{1, 2, 3}; xs[0] += 10; return xs[0] + xs[1] + xs[2]; }
int main() {
    sum();
    int second = sum();
    int third = sum();
    printf("%s %d %d\n", at(1), second, third);
    return 0;
}
