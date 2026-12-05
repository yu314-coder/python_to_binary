// Two inherited constructors beside one the class writes itself, which hands the base a literal for a `const string &`.
#include <iostream>
#include <string>
using namespace std;
class Animal {
protected: string name; int legs;
public:
    explicit Animal(string n) : name(n), legs(4) { cout << "+" << name << " "; }
    Animal(const string &n, int l) : name(n), legs(l) { cout << "+" << name << l << " "; }
    virtual ~Animal() { cout << "-" << name << " "; }
    virtual string speak() const = 0;
};
class Dog : public Animal {
public:
    using Animal::Animal;
    string speak() const override { return name + " woofs"; }
};
struct Bird : Animal {
    using Animal::Animal;
    Bird() : Animal("bird", 2) {}
    string speak() const override { return name + " sings on " + to_string(legs); }
};
int main() {
    { Dog d("rex"); Dog e("tri", 3); Bird b; Bird c("owl", 2); cout << d.speak() << " " << e.speak() << " " << b.speak() << " " << c.speak() << " "; }
    cout << "\n";
    return 0;
}
