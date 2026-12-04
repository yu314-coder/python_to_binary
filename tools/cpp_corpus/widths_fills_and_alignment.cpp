// setw, setfill, left, right and internal, width() and fill(), and a boolalpha bool that leaves the width for the next value.
#include <iostream>
#include <iomanip>
#include <string>
int main() {
    std::string name = "ab";
    std::cout << "[" << std::setw(6) << 42 << "][" << std::left << std::setw(6) << 42 << "][" << std::right << std::setw(6) << name << "]\n";
    std::cout << "[" << std::setfill('*') << std::setw(8) << -3.5 << "][" << std::internal << std::setw(8) << -42 << "][" << std::setw(8) << std::showbase << std::hex << 255 << std::dec << std::noshowbase << "]\n";
    std::cout << std::setfill(' ') << std::left << "[" << std::setw(5) << 'x' << "][" << std::setw(4) << true << "][" << std::setw(7) << std::boolalpha << false << "]\n";
    std::cout << std::right;
    std::cout.width(5); std::cout.fill('0'); std::cout << 7 << "|" << 8 << "\n";
    return 0;
}
