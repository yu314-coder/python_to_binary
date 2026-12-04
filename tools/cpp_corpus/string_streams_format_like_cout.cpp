// A string stream formats as cout does: fixed, setw, hex, boolalpha, setfill and a float.
#include <iostream>
#include <iomanip>
#include <sstream>
#include <string>
int main() {
    std::ostringstream os;
    os << std::fixed << std::setprecision(3) << 3.14159 << "|" << std::setw(5) << 42 << "|" << std::hex << 255 << "|" << true << "|" << 1.5f;
    std::cout << os.str() << "\n";
    std::stringstream ss;
    ss << std::boolalpha << false << " " << std::setfill('0') << std::setw(4) << 7 << " " << (short)-2 << " " << 2.5;
    std::cout << ss.str() << "\n";
    std::string line = ss.str();
    std::istringstream in("12 34");
    int a = 0, b = 0;
    in >> a >> b;
    std::cout << a + b << "\n";
    return 0;
}
