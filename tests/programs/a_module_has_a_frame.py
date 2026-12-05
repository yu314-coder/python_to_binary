"""A module's body runs under a frame, as it does in CPython.

Whatever looks up the stack for the module that is calling it - a named
tuple working out where it was made, an enum, a warning, a class library
resolving annotations - finds one, named `<module>`, with the module's own
globals.
"""

import collections
import enum
import sys
import typing
import warnings

frame = sys._getframe(0)
print(frame.f_code.co_name, frame.f_globals is globals(), frame.f_locals is globals())
print(frame.f_globals["__name__"], frame.f_back is None)

Point = collections.namedtuple("Point", "x y")
print(Point.__module__, Point(1, 2))


class Colour(enum.Enum):
    RED = 1


Pair = typing.NamedTuple("Pair", [("a", int), ("b", int)])
T = typing.TypeVar("T")
print(Colour.__module__, Pair.__module__, T.__module__)


def made_in_a_function():
    return collections.namedtuple("Inner", "v")


print(made_in_a_function().__module__)

with warnings.catch_warnings(record=True) as seen:
    warnings.simplefilter("always")
    warnings.warn("old", DeprecationWarning)
    print(len(seen), seen[0].category.__name__)

try:
    sys._getframe(5)
except ValueError as error:
    print(error)

try:
    raise KeyError("kept")
except KeyError as error:
    print(repr(error))
