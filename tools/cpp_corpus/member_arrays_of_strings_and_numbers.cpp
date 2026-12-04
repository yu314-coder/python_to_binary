// A struct with an array of strings and a two-dimensional array of numbers, read and joined
#include <iostream>
#include <string>
struct Team { std::string names[3]; int scores[2][2]; };
int main() {
    Team t;
    t.names[0] = "ann"; t.names[1] = "bob"; t.names[2] = "cy";
    t.scores[1][0] = 7; t.scores[0][1] = 3;
    std::cout << t.names[1] << " " << t.names[2].size() << " " << t.scores[1][0] + t.scores[0][1] << "\n";
    std::string joined = t.names[0] + "+" + t.names[1];
    std::cout << joined << "\n";
    return 0;
}
