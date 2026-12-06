#include <string>
namespace { int hidden = 3; }
static std::string label(int n) { return "third" + std::to_string(n); }
static int helper(int a, int b) { return a - b; }
static int helper(double d) { return (int)(d * 2); }
struct Holder { int helper; static int count; };
int Holder::count = 4;
std::string third() { Holder h; h.helper = 2; return label(helper(9, 4) + helper(1.5) + h.helper + Holder::count + hidden); }
