// Member arrays of objects built in order and destroyed in reverse; a grid of strings copied
#include <cstdio>
#include <string>
struct Noisy { int id; Noisy() { static int next = 0; id = next++; printf("make %d\n", id); } ~Noisy() { printf("gone %d\n", id); } };
class Holder { public: Noisy first; Noisy row[3]; Noisy last; Holder() { printf("holder\n"); } ~Holder() { printf("~holder\n"); } };
struct Grid { std::string cells[2][2]; };
int main() {
    { Holder h; printf("ids %d %d %d\n", h.first.id, h.row[2].id, h.last.id); }
    Grid g; g.cells[1][0] = "x"; g.cells[0][1] = "yz";
    Grid copy = g;
    printf("%s %s %zu\n", copy.cells[1][0].c_str(), copy.cells[0][1].c_str(), copy.cells[1][1].size());
    return 0;
}
