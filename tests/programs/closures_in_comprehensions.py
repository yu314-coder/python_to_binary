"""A closure made inside a comprehension sees the target as Python binds it: every one the last value."""
fs = [lambda: i for i in range(3)]
print([f() for f in fs])
gs = [(lambda x: x + i) for i in range(3)]
print([g(10) for g in gs])
def outer():
    return [lambda: j * j for j in range(4)]
print([f() for f in outer()])
