// A map's erase by key and by iterator, reached through a shared_ptr, a raw pointer and the object itself
#include <cstdio>
#include <map>
#include <memory>
#include <string>
struct T { long size = 0; };
struct Session { std::map<std::string, T> transfers; };
int main() {
    auto session = std::make_shared<Session>();
    Session plain;
    Session *p = &plain;
    const char *names[4] = {"a", "b", "c", "d"};
    for (int i = 0; i < 4; i++) {
        session->transfers[names[i]].size = i;
        plain.transfers[names[i]].size = i * 10;
    }
    const std::string a = "a";
    std::string b = "b";
    size_t first = session->transfers.erase(a);
    session->transfers.erase(b);
    session->transfers.erase(std::string("zz"));
    auto it = session->transfers.find("c");
    auto next = session->transfers.erase(it);
    p->transfers.erase(a);
    plain.transfers.erase(std::string("d"));
    printf("%d %d %s\n", (int)first, (int)session->transfers.size(), next->first.c_str());
    printf("%d %ld\n", (int)plain.transfers.size(), plain.transfers.begin()->second.size);
    return 0;
}
