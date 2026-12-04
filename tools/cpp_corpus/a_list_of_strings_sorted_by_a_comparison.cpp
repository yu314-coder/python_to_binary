// A list of strings and of ints, sorted, walked by range.
#include <cstdio>
#include <list>
#include <string>
int main() {
    std::list<int> xs;
    xs.push_back(3); xs.push_back(1); xs.push_front(4); xs.push_back(1); xs.push_back(5);
    int sum = 0;
    for (int x : xs) { sum += x; }
    printf("%lu %d %d %d\n", xs.size(), xs.front(), xs.back(), sum);
    xs.sort();
    for (int x : xs) { printf("%d ", x); }
    printf("\n");
    std::list<std::string> words;
    words.push_back("pear"); words.push_back("fig"); words.push_front("apple");
    for (const std::string &w : words) { printf("%s ", w.c_str()); }
    printf("\n");
    return 0;
}
