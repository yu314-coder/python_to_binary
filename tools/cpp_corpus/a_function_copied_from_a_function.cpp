// function<int(int)> again = slow; copies the holder and what it holds.
#include <iostream>
#include <string>
#include <vector>
#include <functional>
#include <utility>
using namespace std;
int twice(int x) { return 2 * x; }
int main() {
    vector<function<int(int)>> fs;
    fs.push_back(twice);
    fs.push_back([](int x) { return x + 1; });
    int total = 0;
    for (auto &f : fs) total += f(5);
    cout << total << "\n";
    function<int(int)> slow = twice;
    function<int(int)> again = slow;
    cout << again(4) << "\n";
}
