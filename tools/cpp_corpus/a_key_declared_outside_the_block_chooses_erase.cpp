// SidecarBridge's shape: the key is declared by the loop around the block that erases it
#include <cstdio>
#include <map>
#include <memory>
#include <string>
std::string jsonString(const std::string &a, const char *k) { return a + k; }
class Transport {
public:
    struct Session { struct TransferState { long expectedSize = 0; long offset = 0; }; std::map<std::string, TransferState> transfers; bool closed = false; };
    void handle();
};
void Transport::handle() {
    auto session = std::make_shared<Session>();
    auto closeSession = [&] { session->closed = true; };
    session->transfers["xa"].expectedSize = 0;
    session->transfers["xb"].expectedSize = 4;
    std::string all[3] = {"x", "x", "y"};
    std::string kinds[3] = {"complete", "other", "complete"};
    int n = 0;
    while (n < 3) {
        const std::string transfer = all[n];
        const std::string kind = kinds[n];
        n++;
        const std::string transferID = jsonString(transfer, "a");
        if (kind == "other") {
            continue;
        } else if (kind == "complete") {
            auto found = session->transfers.find(transferID);
            if (found == session->transfers.end() || found->second.offset != found->second.expectedSize) {
                continue;
            }
            const long completedSize = found->second.expectedSize;
            const std::string digest = jsonString(transfer, "sha256");
            session->transfers.erase(transferID);
            printf("%ld %s\n", completedSize, digest.c_str());
        }
    }
    closeSession();
    printf("%d %d\n", (int)session->transfers.size(), (int)session->closed);
}
int main() { Transport t; t.handle(); return 0; }
