// Objects held by shared_ptr destroyed when the last holder goes, counted along the way; a holder of a derived class seen as its base.
#include <cstdio>
#include <memory>
#include <vector>
struct Noisy { int id; Noisy(int i) : id(i) { printf("make %d\n", id); } ~Noisy() { printf("drop %d\n", id); } };
struct Base { virtual ~Base() { printf("~Base\n"); } virtual int id() const { return 1; } };
struct Derived : Base { ~Derived() { printf("~Derived\n"); } int id() const { return 2; } };
int main() {
    {
        std::shared_ptr<Noisy> a = std::make_shared<Noisy>(1);
        {
            std::shared_ptr<Noisy> b = a;
            printf("count %ld\n", a.use_count());
            std::vector<std::shared_ptr<Noisy> > keep;
            keep.push_back(b);
            printf("count %ld\n", a.use_count());
        }
        printf("count %ld\n", a.use_count());
        a.reset(new Noisy(2));
        printf("after reset\n");
        std::shared_ptr<Noisy> c;
        c = a;
        printf("count %ld %d\n", c.use_count(), c->id);
    }
    printf("--\n");
    {
        std::shared_ptr<Derived> d = std::make_shared<Derived>();
        std::shared_ptr<Base> b = d;
        printf("%d %ld\n", b->id(), d.use_count());
    }
    return 0;
}
