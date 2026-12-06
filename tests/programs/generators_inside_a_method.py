import asyncio

class Walker:
    step = 3

    def pairs(self, xs):
        def gen():
            for x in xs:
                yield x * self.step
        return list(gen())

    def later(self, xs):
        def gen(k):
            for x in xs:
                yield x + self.step + k
        g = gen(1)
        return list(g)

    async def gather(self, xs):
        async def one(x):
            await asyncio.sleep(0)
            return x * self.step
        return [await one(x) for x in xs]

    def lam(self, xs):
        return list(map(lambda x: x + self.step, xs))


w = Walker()
print(w.pairs([1, 2]), w.later([1, 2]), asyncio.run(w.gather([1, 2])), w.lam([1]))
