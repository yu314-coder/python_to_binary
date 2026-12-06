// The exception object is destroyed when the handler that caught it is left - by its end, a return, a break, another exception - and kept by a rethrow.
#include <iostream>
#include <string>
#include <stdexcept>
using namespace std;
struct Err {
    int code;
    Err(int c) : code(c) { cout << "ctor " << code << "\n"; }
    Err(const Err &o) : code(o.code + 100) { cout << "copy " << code << "\n"; }
    virtual ~Err() { cout << "dtor " << code << "\n"; }
};
struct Deep : Err {
    string why;
    Deep(int c, string w) : Err(c), why(w) {}
    ~Deep() { cout << "deep gone " << why << "\n"; }
};
void f(int k) {
    if (k == 1) throw Err(1);
    if (k == 2) throw Deep(2, "two");
    if (k == 3) throw 42;
    if (k == 4) throw runtime_error("four");
}
int by_return(int k) {
    try { f(k); }
    catch (const Err &e) { cout << "ret " << e.code << "\n"; return e.code * 10; }
    catch (...) { cout << "other\n"; return -1; }
    return 0;
}
void rethrower(int k) {
    try { f(k); }
    catch (Err &e) {
        try { f(3); } catch (int n) { cout << "inner " << n << "\n"; }
        cout << "rethrow " << e.code << "\n";
        throw;
    }
}
void changer(int k) {
    try { f(k); }
    catch (const Err &e) { cout << "change " << e.code << "\n"; throw runtime_error("changed"); }
}
int main() {
    for (int k = 1; k <= 4; ++k) { int r = by_return(k); cout << "by_return " << r << "\n"; }
    for (int k = 1; k <= 2; ++k) {
        try { rethrower(k); }
        catch (const Deep &d) { cout << "deep " << d.why << "\n"; }
        catch (const Err &e) { cout << "err " << e.code << "\n"; }
        cout << "--\n";
    }
    try { changer(2); } catch (const exception &e) { cout << "got " << e.what() << "\n"; }
    for (int i = 0; i < 3; ++i) {
        try { f(1); }
        catch (Err e) { if (i == 1) { cout << "brk\n"; break; } cout << "cont\n"; continue; }
    }
    try { f(2); } catch (...) { cout << "any\n"; }
    try { try { f(1); } catch (...) { cout << "pass\n"; throw; } }
    catch (Err &e) { e.code = 7; cout << "outer " << e.code << "\n"; }
    cout << "end\n";
    return 0;
}
