def gen(xs, k):
    k = k + 1
    add = lambda v, k=k: v + k
    def mul(v, *, k=k):
        return v * k
    for x in xs:
        yield add(x), mul(x)
        k += 100
print(list(gen([1, 2], 1)))
