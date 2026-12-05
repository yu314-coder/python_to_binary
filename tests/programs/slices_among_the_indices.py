"""A slice among several indices - `a[:, :n]` - is a subscript by a tuple.

The slice inside the tuple is the same slice object a lone `a[1:2]` builds.
This is how every two-dimensional numpy array is read and written.
"""

class Grid:
    def __getitem__(self, key):
        return key
    def __setitem__(self, key, value):
        print("set", key, value)
    def __delitem__(self, key):
        print("del", key)

g = Grid()
n = 2
print(g[:, :2])
print(g[:, :n])
print(g[1:n, ::-1, 3])
print(g[..., None, n:])
print(g[:,])
print(g[(slice(1), 2)])
g[:, :n] = 5
class Ten(Grid):
    def __getitem__(self, key):
        print("get", key)
        return 10
t = Ten()
t[1:, 0] += 1
t[n:, :n, ...] *= 3
del g[::2, n]
idx = (1, 2)
print(g[*idx, :n])
def f(a, k):
    return a[k:, :k, k]
print(f(g, 3))
print([g[i:, :i] for i in range(2)])
