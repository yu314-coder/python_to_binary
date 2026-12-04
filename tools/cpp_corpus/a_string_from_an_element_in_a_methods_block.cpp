// in a method, a block builds a string from an element of a char-pointer array the method declared
#include <cstdio>
#include <string>
class Box { public: void run(); };
void Box::run() {
    const char *kinds[2] = {"one", "two"};
    int n = 0;
    {
        const std::string kind = kinds[n];
        n++;
        printf("%s\n", kind.c_str());
    }
}
int main() { Box b; b.run(); return 0; }
