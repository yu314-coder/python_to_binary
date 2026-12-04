// std::list of ints: walked, sorted, made unique, reversed, edited through iterators, spliced.
#include <cstdio>
#include <list>
#include <string>
static int compared = 0;
struct ByLen { bool operator()(const std::string &a, const std::string &b) const { ++compared; return a.size() < b.size(); } };
static void show(std::list<int> &l) { for (int x : l) { printf("%d ", x); } printf("| %lu\n", l.size()); }
int main() {
    std::list<int> l;
    for (int i = 0; i < 10; ++i) { l.push_back((i * 7) % 5); }
    show(l);
    l.sort(); show(l);
    l.unique(); show(l);
    l.reverse(); show(l);
    l.remove(2); show(l);
    std::list<int>::iterator it = l.begin();
    ++it;
    it = l.insert(it, 42);
    l.insert(l.end(), 7);
    show(l);
    it = l.erase(it);
    printf("after erase %d\n", *it);
    for (std::list<int>::iterator j = l.begin(); j != l.end(); ) { if (*j == 7) { j = l.erase(j); } else { ++j; } }
    show(l);
    std::list<int> other; other.push_back(100); other.push_back(200);
    l.splice(l.begin(), other);
    show(l); printf("other %lu\n", other.size());
    std::list<std::string> w;
    const char *names[] = {"pear", "fig", "banana", "kiwi", "apple", "plum", "cherry", "date"};
    for (const char *n : names) { w.push_back(n); }
    w.sort(ByLen());
    for (auto &s : w) { printf("%s ", s.c_str()); }
    printf("| %d\n", compared);
    std::list<std::string> copy = w;
    copy.pop_front(); copy.push_front("X");
    std::list<std::string> third; third.push_back("q");
    third = copy;
    printf("%s %s %s %lu\n", w.front().c_str(), copy.front().c_str(), third.back().c_str(), third.size());
    return 0;
}
