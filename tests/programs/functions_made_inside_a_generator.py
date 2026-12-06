import asyncio
def gen(xs):
    def mul(v):
        return v * 2
    for x in xs:
        yield mul(x)
async def co(xs):
    async def one(x):
        await asyncio.sleep(0)
        return x + 1
    return [await one(x) for x in xs]
print(list(gen([1, 2])), asyncio.run(co([1, 2])))
