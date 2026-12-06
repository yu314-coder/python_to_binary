import asyncio

class Table:
    rank = {"b": 0, "a": 1, "c": 2}

    def ordered(self, keys, bonus):
        for k in sorted(keys, key=lambda k: self.rank[k] - bonus):
            yield k

    async def fetch(self, xs, scale):
        async def one(x):
            await asyncio.sleep(0)
            return x * scale + len(self.rank)
        def plain(x):
            return (x, scale)
        return [await one(x) for x in xs], [plain(x) for x in xs]

    def chained(self, rows):
        key = lambda r: self.rank[r]
        yield from sorted(rows, key=key)
        yield max(rows, key=lambda r: (self.rank[r], r))


def free(xs, k):
    f = lambda v: v + k
    for x in xs:
        yield f(x)


t = Table()
print(list(t.ordered(["a", "b", "c"], 0)), asyncio.run(t.fetch([1, 2], 10)), list(t.chained(["c", "a"])), list(free([1, 2], 5)))
