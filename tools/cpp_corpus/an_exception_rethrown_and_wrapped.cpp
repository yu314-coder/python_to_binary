// throw; from a handler, and a class deriving from runtime_error caught by its base's what().
#include <iostream>
#include <stdexcept>
#include <string>
using namespace std;
struct AppError : runtime_error { int code; AppError(const string &w, int c) : runtime_error(w), code(c) {} };
int risky(int n) { if (n == 1) throw logic_error("logic"); if (n == 2) throw out_of_range("range"); return n; }
int wrapped(int n) {
    try { return risky(n); }
    catch (const out_of_range &e) { cout << "rethrowing "; throw; }
    catch (const logic_error &e) { throw AppError(string("wrapped ") + e.what(), 1); }
}
int main() { for (int i = 0; i < 3; ++i) { try { cout << wrapped(i) << "\n"; } catch (const AppError &e) { cout << "AE " << e.what() << " " << e.code << "\n"; } catch (const exception &e) { cout << "EX " << e.what() << "\n"; } }
  return 0; }
