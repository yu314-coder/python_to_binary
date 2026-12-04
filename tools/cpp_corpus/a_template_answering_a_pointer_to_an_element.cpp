// A template answering one of two element pointers, and a method called on what it answered.
#include <cstdio>
#include <string>
template <typename T> const T &bigger(const T &a, const T &b) { return a < b ? b : a; }
template <typename T> T *later(T *a, T *b) { return a < b ? b : a; }
int main() {
    std::string x = "pear", y = "apple";
    std::string arr[2] = {"b", "a"};
    printf("%s %s\n", bigger(x, y).c_str(), later(&arr[0], &arr[1])->c_str());
    return 0;
}
