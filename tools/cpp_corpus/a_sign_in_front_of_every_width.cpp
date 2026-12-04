// Unary minus and plus on numbers of every width and on a method's answer
#include <iostream>
struct Box {
    int w;
    int width() const { return w; }
    unsigned short tag() const { return 65535; }
};
int main() {
    unsigned char uc = 200; short sh = -7; unsigned u = 5; long long ll = 1LL << 40;
    float f = 1.5f; double d = 2.25; bool b = true; char c = 'A';
    std::cout << -uc << " " << +uc << " " << -sh << " " << -u << " " << -ll << "\n";
    std::cout << -f << " " << +d << " " << -b << " " << +c << " " << -c << "\n";
    unsigned long long big = 3;
    std::cout << -big << " " << sizeof(-uc) << sizeof(+c) << "\n";
    Box box{7};
    std::cout << (box.width() > 3) << " " << box.width() % 4 << " " << -box.width() << " " << -box.tag() << "\n";
    return 0;
}
