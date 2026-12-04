// Numbers only: a member left out of the list keeps the value it was declared with
#include <iostream>
struct P { int a; int b = 5; double c = 1.5; int d; };
int main() {
    P p{1};
    P q{1, 2, 3.5};
    P r = {7, 8};
    std::cout << p.a << p.b << " " << p.c << " " << p.d << " | " << q.a << q.b << " " << q.c << q.d << " | " << r.a << r.b << r.c << r.d << "\n";
    return 0;
}
