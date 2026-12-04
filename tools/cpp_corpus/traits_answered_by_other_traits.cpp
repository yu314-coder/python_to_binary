// is_same asked of what remove_reference, remove_const and decay answer.
#include <cstdio>
#include <type_traits>
int main() { printf("%d %d %d %d\n", (int)std::is_same<std::decay<const long &>::type, long>::value, (int)std::is_same<std::remove_reference<long &>::type, long>::value, (int)std::is_same<std::remove_const<const long>::type, long>::value, (int)std::is_same<std::decay<long &>::type, long>::value); return 0; }
