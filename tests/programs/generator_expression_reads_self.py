class Codec:
    code_len = 2

    def encode(self, codes):
        return b"".join(c.to_bytes(self.code_len, "big") for c in codes)

    def total(self, rows):
        return sum(self.code_len * r for r in rows if r != self.code_len)

    @classmethod
    def names(cls, items):
        return list(cls.__name__ + str(i) for i in items)

    def nested(self, grid):
        return [sum(self.code_len + v for v in row) for row in grid]

    def lazy(self, xs):
        g = (self.code_len + x for x in xs)
        self.code_len = 10
        return list(g)


print(Codec().encode([1, 258]))
print(Codec().total([1, 2, 3]))
print(Codec.names([1, 2]))
print(Codec().nested([[1, 2], [3]]))
print(Codec().lazy([1, 2]))
