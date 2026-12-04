// A program's own class named string, beside std::string
#include <iostream>
#include <cstring>
class string {
public:
    char data[32];
    string(const char *s) { std::strcpy(data, s); }
    int size() const { return (int)std::strlen(data); }
};
int main() {
    string mine("hello");
    std::string theirs = "world!";
    std::cout << mine.data << " " << mine.size() << " " << theirs << " " << theirs.size() << "\n";
    return 0;
}
