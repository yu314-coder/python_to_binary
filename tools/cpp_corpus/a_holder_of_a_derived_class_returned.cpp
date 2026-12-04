// return make_unique<Add>(move(l), move(r)); from a function answering unique_ptr<Expr>, with move unqualified.
#include <iostream>
#include <memory>
using namespace std;
struct Expr { virtual ~Expr() {} virtual int eval() const = 0; };
struct Num : Expr { int v; Num(int x) : v(x) {} int eval() const override { return v; } };
struct Add : Expr { unique_ptr<Expr> l, r; Add(unique_ptr<Expr> a, unique_ptr<Expr> b) : l(move(a)), r(move(b)) {} int eval() const override { return l->eval() + r->eval(); } };
unique_ptr<Expr> make(int a, int b) {
    unique_ptr<Expr> l = make_unique<Num>(a);
    unique_ptr<Expr> r = make_unique<Num>(b);
    return make_unique<Add>(move(l), move(r));
}
int main() { cout << make(3, 4)->eval() << "\n"; }
