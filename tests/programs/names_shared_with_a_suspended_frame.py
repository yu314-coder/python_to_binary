import asyncio

class Service:
    def __init__(self): self.base = 100; self.log = []

    async def run(self, jobs, factor):
        import json
        from collections import OrderedDict as OD

        class Result:
            def __init__(self, v): self.v = v
            def show(self): return f"<{self.v}>"

        async def work(j):
            await asyncio.sleep(0)
            return Result(j * factor + self.base)

        def note(r):
            self.log.append(r.show())
            return r

        async def both(j):
            r = await work(j)
            return note(r)

        def fact(n):
            return 1 if n < 2 else n * fact(n - 1)

        out = OD()
        for j in jobs:
            r = await both(j)
            out[j] = r.v
        await asyncio.sleep(0)
        return json.dumps(out), fact(5), self.log

    def stream(self, n):
        def square(v): return v * v
        cube = lambda v: square(v) * v
        for i in range(n):
            yield cube(i) + self.base
        import math
        yield math.floor(2.5)

s = Service()
print(asyncio.run(s.run([1, 2], 10)))
print(list(s.stream(3)))
def outer():
    total = 0
    for i in range(3):
        total += i
        f = lambda: total
        yield f()
    def bump(n):
        nonlocal total
        total += n
        return total
    yield bump(10)
    yield total
    fs = [lambda k=k: k + total for k in range(2)]
    yield [g() for g in fs]
print(list(outer()))
import inspect
def sig():
    k = 1
    def helper(a, b=2): return a + b + k
    yield str(inspect.signature(helper)), helper(1)
print(list(sig()))
