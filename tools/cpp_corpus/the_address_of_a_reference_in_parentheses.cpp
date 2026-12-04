// &(sh) and &(m): the parentheses change nothing about whose address it is.
#include <iostream>
using namespace std;
struct Shape { int id = 1; virtual ~Shape() {} };
struct Rect : Shape { int w = 5; };
int main() {
    Rect r;
    Shape &sh = r;
    Rect *d = (Rect *)&(sh);
    cout << d->w << "\n";
    int n = 7; int &m = n; int *ip = &(m);
    *ip = 9;
    cout << n << "\n";
}
