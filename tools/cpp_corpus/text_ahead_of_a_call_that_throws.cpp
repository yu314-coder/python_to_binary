// `cout << "c " << f()` writes `c ` before f runs, and before f throws.
#include <iostream>
#include <stdexcept>
using namespace std;
int noisy(int k) { cout << "[call " << k << "]"; if (k > 5) throw runtime_error("big"); return k * 2; }
int main() {
    cout << "a " << noisy(1) << " b " << noisy(2) << "\n";
    try { cout << "c " << noisy(9) << "\n"; } catch (const exception &e) { cout << "caught " << e.what() << "\n"; }
    return 0;
}
