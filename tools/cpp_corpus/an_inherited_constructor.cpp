// `using Animal::Animal;` - the base's constructors are the derived class's.
#include <iostream>
#include <string>
using namespace std;
class Animal {
protected: string name;
public:
    explicit Animal(string n) : name(n) { cout << "+" << name << " "; }
    virtual ~Animal() { cout << "-" << name << " "; }
    virtual string speak() const = 0;
};
class Dog : public Animal {
public:
    using Animal::Animal;
    string speak() const override { return name + " woofs"; }
};
int main() {
    { Dog d("rex"); cout << d.speak() << " "; }
    cout << "\n";
    return 0;
}
