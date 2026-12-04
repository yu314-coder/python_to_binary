// A brace list inside a brace list: points in a rectangle, a point in a named struct, an empty vector member.
#include <cstdio>
#include <string>
#include <vector>
struct Point { int x, y; };
struct Rect { Point a, b; };
struct Named { std::string name; Point at; };
struct Team { std::string title; std::vector<int> scores; };
int main() {
    Rect r{{0, 0}, {4, 3}};
    Rect s = {{1, 1}, {2, 2}};
    Named n{"pin", {5, 6}};
    Team t{"blue", {}};
    t.scores.push_back(9);
    printf("%d %d %d %s %d %s %lu\n", r.b.x * r.b.y, s.a.x + s.b.y, n.at.x + n.at.y, n.name.c_str(), t.scores[0], t.title.c_str(), t.scores.size());
    return 0;
}
