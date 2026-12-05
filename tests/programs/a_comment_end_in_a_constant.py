"""A constant may hold the two characters that end a C comment."""

import re

m = re.search(r"/Base\s*/(\w+)", "/Base /Name")
print(m.group(1))
d = {"*/": 1, "a*/b": 2, "/* x */": 3}
print(d["*/"], d["a*/b"], d["/* x */"], "*/".join(["a", "b"]))


def named(**kw):
    return sorted(kw)


print(named(a=1, b=2), getattr(m, "group")(0), b"*/ \\".decode())
