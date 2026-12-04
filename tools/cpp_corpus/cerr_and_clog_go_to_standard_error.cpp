// cerr and clog write to standard error, so standard output holds only what cout wrote; each line is flushed, so the two streams merged read in the order they were written.
#include <iostream>
int main() {
    std::cout << "out1" << std::endl;
    std::cerr << "err1" << std::endl;
    std::clog << "log1" << std::endl;
    std::cout << "out2" << std::endl;
    return 0;
}
