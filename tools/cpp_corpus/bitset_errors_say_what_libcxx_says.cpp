// A bitset's overflow and out-of-range errors carry libc++'s messages
#include <bitset>
#include <iostream>
#include <stdexcept>
int main(){ std::bitset<100> b; b[80]=1; try { b.to_ullong(); } catch (const std::overflow_error &e) { std::cout << e.what() << "\n"; } std::bitset<10> s; try { s.set(20); } catch (const std::out_of_range &e) { std::cout << e.what() << "\n"; } try { s.reset(20); } catch (const std::out_of_range &e) { std::cout << e.what() << "\n"; } try { s.flip(20); } catch (const std::out_of_range &e) { std::cout << e.what() << "\n"; } try { std::bitset<4> x(std::string("01"), 5); } catch (const std::out_of_range &e) { std::cout << e.what() << "\n"; } }
