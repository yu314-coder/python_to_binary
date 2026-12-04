// u->email.value_or("(no mail)") where u is an optional<User> declared in the if.
#include <iostream>
#include <optional>
#include <string>
using namespace std;
struct User { string name; optional<string> email; };
optional<User> lookup(int id) {
    if (id == 1) { User u; u.name = "ann"; u.email = string("ann@x"); return u; }
    if (id == 2) { User u; u.name = "bob"; return u; }
    return nullopt;
}
int main() {
    for (int id = 1; id <= 3; id++) {
        if (auto u = lookup(id)) cout << u->name << ":" << u->email.value_or("(no mail)") << "\n";
        else cout << "missing\n";
    }
}
