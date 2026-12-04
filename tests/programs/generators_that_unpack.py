"""A generator whose `for` unpacks: pairs, nested tuples, a starred name, and the expressions that do the same."""


def pairs(d):
    for k, v in d.items():
        yield k, v * 2


def nested(rows):
    for i, (a, b) in enumerate(rows):
        yield i + a + b


def starred(rows):
    for first, *rest in rows:
        yield first, len(rest)
        yield sum(rest)


def listed(rows):
    for [a, b] in rows:
        got = yield a - b
        if got:
            yield got


d = {"a": 1, "b": 2}
print(list(pairs(d)))
print(list(nested([(1, 2), (3, 4)])))
print(list(starred([(1, 2, 3), (4,), (5, 6)])))
g = listed([(5, 1), (9, 2)])
print(next(g), g.send("sent"), next(g))
print(sorted((n, v * 2) for n, v in d.items()))
print(list((a + b) for a, b in [(1, 2), (3, 4)]))
print(sum(x * y for x, y in zip(range(4), range(4))))
print(max((v, k) for k, v in d.items()), dict((v, k) for k, v in d.items()))
print(list(i * a for i, (a, _) in enumerate([(2, 0), (3, 0)]) if a > 2))
