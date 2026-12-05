// `"+" + names[1]` on an array of strings is a string; the same on one string's character is not asked for
#include <iostream>
#include <string>
struct Team { std::string names[3]; std::string lead; };
int main() {
    Team t;
    t.names[0] = "ann"; t.names[1] = "bob"; t.names[2] = "cy"; t.lead = "dee";
    std::string local[2];
    local[0] = "x"; local[1] = "y";
    std::string a = t.names[0] + "+" + t.names[1];
    std::string b = "<" + t.names[2] + ">";
    std::string c = "[" + local[1] + "]" + t.lead;
    std::string d = std::string("k") + t.lead[1] + local[0][0];
    std::cout << a << " " << b << " " << c << " " << d << "\n";
    return 0;
}
