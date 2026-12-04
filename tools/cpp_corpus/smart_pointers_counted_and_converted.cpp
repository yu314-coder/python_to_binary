// shared_ptr use_count, and unique_ptr<Base> from new Derived and from make_unique<Derived>.
#include <cstdio>
#include <memory>
struct Base { virtual ~Base() { printf("~Base\n"); } virtual int id() const { return 1; } };
struct Derived : Base { ~Derived() { printf("~Derived\n"); } int id() const { return 2; } };
int main() {
    std::shared_ptr<int> a = std::make_shared<int>(5);
    std::shared_ptr<int> b = a;
    printf("%ld %d\n", a.use_count(), *b);
    b.reset();
    printf("%ld\n", a.use_count());
    std::unique_ptr<Base> p(new Derived());
    std::unique_ptr<Base> q = std::make_unique<Derived>();
    printf("%d %d\n", p->id(), q->id());
    return 0;
}
