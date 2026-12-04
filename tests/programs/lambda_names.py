"""What a lambda answers when asked its name, and that its signature still reads."""
import inspect

g = lambda: 0
h = lambda a, b=2, *rest, key=None: a
print(g.__name__, (lambda x: x).__name__, h.__name__)
print(str(inspect.signature(h)), h(5))


def f():
    return lambda q: q + 1


print(f().__name__, f()(1), f.__name__)
print(sorted([3, 1, 2], key=lambda v: -v), list(map(lambda v: v * 2, [1, 2])))
