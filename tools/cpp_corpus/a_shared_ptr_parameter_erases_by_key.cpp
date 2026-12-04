// erase by key through a shared_ptr parameter, in a member function, after a find
#include <cstdio>
#include <map>
#include <memory>
#include <string>
struct Session { struct TransferState { long expectedSize = 0; long offset = 0; }; std::map<std::string, TransferState> transfers; };
std::string jsonString(const std::string &a, const char *) { return a + "!"; }
class Transport {
public:
    void loop(std::shared_ptr<Session> session) {
        std::string ids[2] = {"a", "c"};
        for (int i = 0; i < 2; i++) {
            const std::string transferID = ids[i];
            auto found = session->transfers.find(transferID);
            if (found == session->transfers.end() || found->second.offset != found->second.expectedSize) {
                continue;
            }
            const long completedSize = found->second.expectedSize;
            const std::string digest = jsonString(transferID, "sha256");
            session->transfers.erase(transferID);
            printf("%ld %s %d\n", completedSize, digest.c_str(), (int)session->transfers.size());
        }
    }
};
int main() {
    auto session = std::make_shared<Session>();
    session->transfers["a"].expectedSize = 0;
    session->transfers["b"].expectedSize = 4;
    Transport t;
    t.loop(session);
    return 0;
}
