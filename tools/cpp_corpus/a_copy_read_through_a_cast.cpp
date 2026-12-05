// `Rect copy = *static_cast<Rect *>(&b);` - a copy of the base part is an object of its own: copied as one, and destroyed.
#include <iostream>
using namespace std;
struct A { int n; A(int k) : n(k) {} virtual ~A() { cout << "~A" << n << " "; } };
struct B : A { B() : A(7) {} ~B() { cout << "~B "; } };
int main() {
    B b;
    { A copy = *static_cast<A *>(&b); cout << copy.n << " "; }
    { A *p = &b; A two = *p; cout << two.n << " "; }
    { A three = *(A *)&b; cout << three.n << " "; }
    { A four = static_cast<A &>(b); cout << four.n << " "; }
    { A five = b; cout << five.n << " "; }
    cout << "| ";
    return 0;
}
