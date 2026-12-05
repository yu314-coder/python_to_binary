"""What a `lambda` or a `def` binds for itself is its own.

`sorted(boxes, key=lambda b: b[0])` ahead of `for b in items:` shares no
`b` with the function around it.
"""

def order(boxes):
    items = sorted(boxes, key=lambda b: b[0])
    out = []
    for b in items:
        out.append(b)
    return out


print(order([(3, 1), (1, 2)]))


def defaults(xs):
    fs = []
    for b in xs:
        fs.append(lambda v, b=b: v + b)
    b = 100
    return [f(1) for f in fs]


print(defaults([1, 2]))


def inner_def(xs):
    def key(b):
        return -b
    out = []
    for b in sorted(xs, key=key):
        out.append(b)
    def late():
        return b
    b = 7
    return out, late()


print(inner_def([1, 3, 2]))


def assigns_its_own(xs):
    def total():
        acc = 0
        for n in xs:
            acc += n
        return acc
    acc = "outer"
    for n in ("a", "b"):
        acc += n
    return total(), acc, n


print(assigns_its_own([1, 2, 3]))


def rebinds(xs):
    count = 0
    def bump():
        nonlocal count
        count += 1
        return count
    for count in xs:
        bump()
    return count


print(rebinds([10, 20]))


def both(xs):
    pick = lambda b: b * 2
    use = lambda: b
    for b in xs:
        pass
    return pick(5), use()


print(both([1, 2, 3]))


def nested_lambda(rows):
    keyed = sorted(rows, key=lambda r: min(r, key=lambda c: -c))
    out = []
    for r in keyed:
        for c in r:
            out.append(c)
    return out


print(nested_lambda([(1, 9), (5, 2)]))


def kwonly(xs):
    fs = [lambda *, k=k: k for k in xs]
    g = lambda *args, **kw: (args, sorted(kw))
    for args in xs:
        kw = args
    return [f() for f in fs], g(1, a=2), args, kw


print(kwonly([1, 2]))
