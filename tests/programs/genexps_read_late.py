"""A generator expression reads the names around it when it is asked.

Written in a loop, in another genexp, in a comprehension, in a generator or
a coroutine: what it reads of the scope it is written in is the variable,
not the value that was there when it was made.
"""

def pick(items):
    out = []
    for n in items:
        r = n * 2
        out.append(next((x for x in [2, 4, 6] if x == r), None))
    return out

print(pick([1, 2]))

def quads(spans):
    out = []
    for x0, x1 in spans:
        pts = ((x0, x1), (x1, x0))
        out.append(tuple(tuple(round(v, 1) for v in p) for p in pts))
    return out

print(quads([(1.25, 2.35), (3.45, 4.55)]))

def late(items):
    kept = []
    for n in items:
        r = n * 10
        kept.append(x + r for x in (1, 2))
    return [list(g) for g in kept]

print(late([1, 2, 3]))

def after(xs):
    k = 1
    g = (x * k for x in xs)
    k = 100
    return list(g)

print(after([1, 2]))

def inner_reads_outer(rows):
    out = []
    for scale in (1, 2):
        out.append(tuple(tuple(v * p[0] * scale for v in p) for p in rows))
    return out

print(inner_reads_outer([(1, 2), (3, 4)]))

def anyall(words, wanted):
    hits = 0
    for w in words:
        key = w.lower()
        if any(key == k for k in wanted) and all(c != "!" for c in key):
            hits += 1
        total = sum(len(k) for k in wanted if k != key)
    return hits, total

print(anyall(["A", "b", "C!"], ["a", "c!"]))

def shadow(xs):
    r = 5
    a = list(r for r in xs)
    out = []
    for q in xs:
        r = q + 1
        out.append(sum(y for y in xs if y < r))
    return a, out, r

print(shadow([1, 2, 3]))

def while_loop():
    i = 0
    got = []
    while i < 3:
        i += 1
        got.append(next(x for x in range(10) if x > i))
    return got

print(while_loop())

def with_lambda(items):
    fs = []
    for n in items:
        fs.append(lambda: sum(x for x in range(n)))
    return [f() for f in fs]

print(with_lambda([2, 4]))

def lists(rows, ks):
    out = []
    for scale in (1, 2):
        out.append([sum(v * k * scale for v in row) for k in ks for row in rows])
        out.append({k: tuple(v + k for v in rows[0]) for k in ks})
        out.append(sorted({max(v - k for v in rows[1]) for k in ks}))
    return out

print(lists([(1, 2), (3, 4)], [1, 10]))

def late_inner(xs, ps):
    gens = list((v * p for v in xs) for p in ps)
    return [list(g) for g in gens]

print(late_inner([1, 2], [1, 10, 100]))

def three(cube):
    return tuple(tuple(tuple(c * len(b) * len(a) for c in b) for b in a) for a in cube)

print(three([[(1, 2)], [(3,), (4, 5)]]))

def param(k, xs):
    g = (x + k for x in xs)
    k = 50
    return list(g)

print(param(1, [1, 2]))

class Box:
    def __init__(self, items):
        self.items = items
    def find(self, wanted):
        found = []
        for w in wanted:
            low = w.lower()
            found.append(next((i for i in self.items if i == low), "?"))
            found.append(any(i.startswith(low) for i in self.items))
        return found

print(Box(["a", "bc"]).find(["A", "B", "z"]))

def conds(xs):
    out = []
    for lim in (1, 2, 3):
        out.append(sum(x for x in xs if x > lim if x != lim + 1))
        out.append(list(x * y for x in xs if x > lim for y in range(lim)))
    return out

print(conds([1, 2, 3, 4]))

def nested_def(n):
    acc = []
    for i in range(n):
        def inner(q):
            return sum(q * z for z in range(i + 1))
        acc.append(inner(i))
    return acc

print(nested_def(3))

def unpack(pairs):
    out = []
    for a, b in pairs:
        t = a + b
        out.append(max((x * t for x in (a, b)), default=0))
        out.append(",".join(str(x + a) for x in range(b)))
    return out

print(unpack([(1, 2), (3, 1)]))

def try_loop(xs):
    out = []
    for x in xs:
        try:
            lim = 10 // x
        except ZeroDivisionError:
            lim = -1
        finally:
            out.append(min((y for y in (5, 6, 7) if y > lim), default=None))
    return out

print(try_loop([0, 1, 2]))

def walrus(xs):
    out = []
    for x in xs:
        if (lim := x * 2) and any(y == lim for y in xs):
            out.append(lim)
    return out

print(walrus([1, 2, 4]))

top = []
for n in (1, 2):
    r = n * 3
    top.append(next((x for x in (3, 6) if x == r), None))
    top.append(tuple(tuple(v * q[0] for v in q) for q in ((n, r),)))
print(top)

def lambdas_in_loop(n):
    out = []
    for base in range(n):
        fs = [lambda: i + base for i in range(2)]
        out.append([f() for f in fs])
    return out

print(lambdas_in_loop(2))

def gen(items):
    for n in items:
        r = n + 1
        yield max(x * r for x in (1, 2))

print(list(gen([1, 2])))


def gen2(rows):
    for row in rows:
        yield tuple(v * 2 for v in row)

print(list(gen2([(1, 2), (3,)])))

def gen3(rows, k):
    total = 0
    for row in rows:
        total += sum(v * k for v in row)
        k += 1
        yield total, tuple(tuple(v + total + w for v in row) for w in (0, k))

print(list(gen3([(1, 2), (3,)], 2)))

def gen_late(xs):
    k = 1
    g = (x * k for x in xs)
    k = 10
    yield list(g)
    kept = []
    for q in xs:
        kept.append(q + y for y in (1, 2))
    yield [list(one) for one in kept]

print(list(gen_late([1, 2, 3])))

import asyncio

async def co(xs):
    out = []
    for x in xs:
        lim = x * 2
        await asyncio.sleep(0)
        out.append(any(y == lim for y in xs))
        out.append(sum(y for y in xs if y < lim))
    return out

print(asyncio.run(co([1, 2, 3])))

def g5():
    def helper(n):
        return n * 2
    yield list(helper(v) for v in (1, 2))
print(list(g5()))
