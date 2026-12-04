// cin >> p.x >> v[0] reads into the member and the element, not copies of them.
#include <iostream>
#include <vector>
struct P { int x, y; };
int main() { P p; std::vector<int> v(2); std::cin >> p.x >> p.y >> v[0] >> v[1]; std::cout << p.x + p.y + v[0] + v[1] << "\n"; return 0; }
