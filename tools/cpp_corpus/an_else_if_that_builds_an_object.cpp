// An `else if` whose condition builds an object only when the branches before it were not taken.
#include <cstdio>
#include <string>
std::string tag(int i) { printf("[tag %d]", i); return i % 2 ? "odd" : "even"; }
int main() {
    for (int i = 0; i < 4; i++) {
        if (i == 0 && tag(i) == "even") printf("zero\n");
        else if (i == 1 && tag(i) == "odd") printf("one\n");
        else if (i > 5 || tag(i).size() == 4) printf("even-ish %d\n", i);
        else printf("other %d\n", i);
    }
    return 0;
}
