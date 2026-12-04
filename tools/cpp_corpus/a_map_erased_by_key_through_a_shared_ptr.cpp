// `session->transfers.erase(id)` through a shared_ptr, after a find, inside a loop with continue
#include <cstdio>
#include <map>
#include <memory>
#include <string>
struct T { long size = 0; long at = 0; };
struct Session { std::map<std::string, T> transfers; };
int main() {
    auto session = std::make_shared<Session>();
    session->transfers["a"].size = 3;
    session->transfers["b"].size = 4;
    std::string ids[2] = {"a", "c"};
    for (int i = 0; i < 2; i++) {
        const std::string id = ids[i];
        auto found = session->transfers.find(id);
        if (found == session->transfers.end() || found->second.at != 0) {
            continue;
        }
        const long done = found->second.size;
        session->transfers.erase(id);
        printf("%ld %d\n", done, (int)session->transfers.size());
    }
    size_t gone = session->transfers.erase(std::string("b"));
    printf("%d %d\n", (int)gone, (int)session->transfers.size());
    return 0;
}
