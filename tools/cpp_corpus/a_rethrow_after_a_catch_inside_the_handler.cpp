// `throw;` after a try inside the handler caught something else puts the handler's own exception back in flight.
#include <stdio.h>
int risky(int k) { if (k > 2) throw (int)k; if (k == 2) throw 2.5; return k; }
int main() {
    for (int k = 0; k < 5; ++k) {
        try {
            try { printf("%d\n", risky(k)); }
            catch (int n) { try { risky(2); } catch (double d) { printf("d %.1f\n", d); } printf("again %d\n", n); throw; }
        }
        catch (int n) { printf("int %d\n", n); }
        catch (double d) { printf("double %.1f\n", d); }
    }
    return 0;
}
