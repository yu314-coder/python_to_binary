// A template reading what it is given from standard input, for several types.
#include <iostream>
#include <string>
template <typename T> T read_one() { T value{}; std::cin >> value; return value; }
template <typename T> void echo(const T &x) { std::cout << x << "|"; }
int main() {
    int n = read_one<int>(); double d = read_one<double>(); std::string w = read_one<std::string>(); char c = read_one<char>();
    echo(n); echo(d); echo(w); echo(c); echo(n + d); std::cout << "\n";
    return 0;
}
