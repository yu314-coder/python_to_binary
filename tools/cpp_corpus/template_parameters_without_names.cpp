// A function template whose parameter has no name
#include <iostream>
template <typename T> int size_of(T) { return sizeof(T); }
template <typename T, typename U> int both(T, U u) { return sizeof(T) + u; }
int main() { std::cout << size_of(1.5) << " " << size_of('c') << " " << both(1, 2) << "\n"; return 0; }
