// Objects answered by calls and thrown away: each built and taken apart within its own statement.
#include <cstdio>
#include <string>
struct N { int v; N(int x) : v(x) {} N(const N &o) : v(o.v) {} ~N() { printf("drop %d\n", v); } };
static std::string make() { printf("made\n"); return "x"; }
static N build(int k) { return N(k); }
template <typename T> T same(T x) { return x; }
int main() { make(); build(3); N four(4); same(four); printf("end\n"); return 0; }
