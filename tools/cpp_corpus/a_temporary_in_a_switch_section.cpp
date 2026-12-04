// An object made for a statement after a `case` label is made after the label - falling through, in a nested switch, in a section already braced and in the last one, which declares.
#include <iostream>
#include <string>
std::string name(int k) { return "n" + std::to_string(k); }
std::string word(int i) { return i == 1 ? std::string("one") : std::string("other"); }
int main() {
    for (int k = 0; k < 3; k++) {
        switch (k) {
        case 1: std::cout << word(k) << "\n"; break;
        default: std::cout << "-" << word(k).size() << "\n"; break;
        }
    }
    for (int k = 0; k < 5; k++) {
        switch (k) {
        case 0:
            std::cout << "zero " << name(k);
        case 1:
            std::cout << " fell " << name(k + 10) << "\n";
            break;
        case 2: {
            std::string s = name(k);
            std::cout << s << "\n";
        } break;
        case 3:
            switch (k * 2) {
            case 6: std::cout << "inner " << name(6) << "\n"; break;
            default: break;
            }
            break;
        default:
            std::string last = name(k) + "!";
            std::cout << last << "\n";
            break;
        }
    }
    return 0;
}
